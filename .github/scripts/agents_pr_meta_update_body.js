'use strict';

/**
 * agents_pr_meta_update_body.js
 * 
 * External script for the agents-pr-meta workflow's update_body job.
 * This script handles:
 * - Discovering the PR context from various event types
 * - Extracting sections from linked issues
 * - Building and updating PR body with preamble and status blocks
 */

const { PR_TEMPLATE_SKELETON_LINES, visibleChecklistContent, stripPrTemplateControls } = require('./issue_scope_parser');
const path = require('path');
const fs = require('fs');
const os = require('os');
const childProcess = require('child_process');
const { ensureRateLimitWrapped } = require('./github-rate-limited-wrapper.js');
const { isRateLimitError: classifyRateLimitError } = require('./error_classifier');
const { isTrustedKeepaliveStateComment, parseStateComment } = require('./keepalive_state');
const {
  extractIssueNumbersFromText,
  extractClosingIssueNumbersFromText,
  extractIssueSourceFromPull,
  formatSourceContextForLog,
  normalizeSourceType,
  resolvePrSourceContext,
  SOURCE_TYPES,
  VALID_SOURCE_TYPES,
} = require('./source_context.js');

class RateLimitError extends Error {
  constructor(message, options = {}) {
    super(message);
    this.name = 'RateLimitError';
    this.isRateLimit = true;
    this.status = options.status ?? null;
    this.remaining = options.remaining ?? null;
    this.reset = options.reset ?? null;
  }
}

// ========== Utility Functions ==========

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function normalizeWhitespace(text) {
  return String(text || '')
    .replace(/\r\n/g, '\n')
    .split('\n')
    .map((line) => line.trim())
    .join(' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function normalise(value) {
  return String(value ?? '').trim();
}

function extractSection(body, heading) {
  if (!body || !heading) {
    return '';
  }
  const pattern = new RegExp(`^\\s*${heading}\\s*\\n+([\\s\\S]*?)(?=^\\s*\\S|$)`, 'im');
  const match = String(body).match(pattern);
  return match && match[1] ? match[1].trim() : '';
}

function ensureChecklist(text) {
  const raw = String(text || '');
  const lines = raw.split(/\r?\n/);
  if (!lines.some((line) => line.trim())) {
    return '- [ ] —';
  }

  const updated = [];
  let inCodeBlock = false;
  let lastWasList = false;

  for (const rawLine of lines) {
    if (isCodeFenceLine(rawLine)) {
      inCodeBlock = !inCodeBlock;
      updated.push(rawLine.trimEnd());
      lastWasList = false;
      continue;
    }
    if (inCodeBlock) {
      updated.push(rawLine);
      lastWasList = false;
      continue;
    }

    if (!rawLine.trim()) {
      updated.push('');
      lastWasList = false;
      continue;
    }

    const trimmed = rawLine.trim();
    if (trimmed.startsWith('<!--') && trimmed.endsWith('-->')) {
      updated.push(trimmed);
      lastWasList = false;
      continue;
    }
    if (trimmed.startsWith('#')) {
      updated.push(trimmed);
      lastWasList = false;
      continue;
    }

    const listMatch = rawLine.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
    if (listMatch) {
      const indent = listMatch[1];
      const bullet = listMatch[2];
      const remainder = listMatch[3].trim();
      if (!remainder) {
        updated.push(trimmed);
      } else if (/^\[[ xX]\]/.test(remainder)) {
        updated.push(`${indent}${bullet} ${remainder}`);
      } else {
        updated.push(`${indent}${bullet} [ ] ${remainder}`);
      }
      lastWasList = true;
      continue;
    }

    if (lastWasList && /^\s+\S/.test(rawLine)) {
      updated.push(rawLine.trimEnd());
      continue;
    }

    updated.push(`- [ ] ${trimmed}`);
    lastWasList = true;
  }

  return updated.join('\n');
}

function coalesceWrappedChecklist(text) {
  const raw = String(text || '');
  const lines = raw.split(/\r?\n/);
  if (!lines.some((line) => line.trim())) {
    return raw;
  }

  const updated = [];
  let inCodeBlock = false;
  let pendingIndex = null;
  let pendingChecked = false;
  let pendingText = '';
  let pendingPrefix = '';

  const joinerPattern = /\b(and|or|with|to|so|for|of|into|that|in)\s*$/i;

  const parseCheckbox = (line) => {
    const match = line.match(/^(\s*)([-*+]|\d+[.)])\s+\[(x|X| )\]\s+(.+)$/);
    if (!match) {
      return null;
    }
    return {
      indent: match[1],
      bullet: match[2],
      checked: match[3].toLowerCase() === 'x',
      text: match[4].trim(),
    };
  };

  for (const line of lines) {
    if (isCodeFenceLine(line)) {
      inCodeBlock = !inCodeBlock;
      updated.push(line);
      pendingIndex = null;
      continue;
    }
    if (inCodeBlock) {
      updated.push(line);
      pendingIndex = null;
      continue;
    }

    const parsed = parseCheckbox(line);
    if (!parsed) {
      updated.push(line);
      pendingIndex = null;
      continue;
    }

    if (
      pendingIndex !== null &&
      (joinerPattern.test(pendingText)
        || (/^[a-z]/.test(parsed.text) && !/[.!?]$/.test(pendingText)))
    ) {
      const mergedText = `${pendingText} ${parsed.text}`.replace(/\s+/g, ' ').trim();
      const mergedChecked = pendingChecked || parsed.checked;
      const checkbox = mergedChecked ? '[x]' : '[ ]';
      updated[pendingIndex] = `${pendingPrefix}${checkbox} ${mergedText}`;
      pendingText = mergedText;
      pendingChecked = mergedChecked;
      continue;
    }

    const checkbox = parsed.checked ? '[x]' : '[ ]';
    pendingPrefix = `${parsed.indent}${parsed.bullet} `;
    pendingText = parsed.text;
    pendingChecked = parsed.checked;
    pendingIndex = updated.length;
    updated.push(`${pendingPrefix}${checkbox} ${parsed.text}`);
  }

  return updated.join('\n');
}

// Blocks this writer generates. They are output, never source material: a PR whose preamble names
// itself as the source issue (`<!-- meta:issue:N -->`, N = the PR number) is served back through the
// issues API with these blocks in it, and parsing them as the issue nested one more copy of the
// status and context per sync (Orchestrator#1709: 215 context blocks, a 258 KB body, E2BIG in Gate).
const GENERATED_BLOCK_MARKERS = [
  'auto-status-summary',
  'pr-preamble',
  'Updated WORKFLOW_OUTPUTS.md context',
];

function advanceCodeFenceState(line, fence) {
  const match = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
  if (!match) {
    return fence;
  }
  const token = match[1];
  if (!fence) {
    // CommonMark: a backtick fence's info string cannot contain a backtick, so a
    // standalone span such as ```example``` is not a fence opener.
    if (token[0] === '`' && match[2].includes('`')) {
      return fence;
    }
    return token;
  }
  if (token[0] === fence[0] && token.length >= fence.length && !match[2].trim()) {
    return null;
  }
  return fence;
}

function stripGeneratedBlocks(body) {
  const text = String(body || '');
  const lines = text.split('\n');
  const spans = [];
  let offset = 0;
  let fence = null;
  let block = null;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const lineStart = offset;
    offset += line.length + (i < lines.length - 1 ? 1 : 0);
    const trimmed = line.trim();
    if (block) {
      // Fences are not tracked inside a real generated block, so an unclosed fence
      // in one block cannot hide its own end marker or protect a later block.
      if (trimmed === block.start) {
        block.depth += 1;
      } else if (trimmed === block.end) {
        block.depth -= 1;
        if (block.depth === 0) {
          spans.push([block.startIndex, lineStart + line.indexOf(trimmed) + trimmed.length]);
          block = null;
        }
      }
      continue;
    }
    const wasInFence = fence !== null;
    fence = advanceCodeFenceState(line.replace(/\r$/, ''), fence);
    // A marker counts only when it stands alone on a line outside a code fence;
    // the fence delimiter lines themselves are never markers.
    if (wasInFence || fence !== null) {
      continue;
    }
    for (const marker of GENERATED_BLOCK_MARKERS) {
      const start = `<!-- ${marker}:start -->`;
      if (trimmed === start) {
        block = {
          start,
          end: `<!-- ${marker}:end -->`,
          depth: 1,
          startIndex: lineStart + Math.max(0, line.indexOf(trimmed)),
        };
        break;
      }
    }
  }
  // An unterminated block runs to the end of the body: drop it rather than parse it.
  if (block) {
    spans.push([block.startIndex, text.length]);
  }
  if (!spans.length) {
    return text.replace(/\n{3,}/g, '\n\n').trim();
  }
  let out = '';
  let cursor = 0;
  for (const [startIndex, endIndex] of spans) {
    out += text.slice(cursor, startIndex);
    cursor = endIndex;
  }
  out += text.slice(cursor);
  return out.replace(/\n{3,}/g, '\n\n').trim();
}

function extractBlock(body, marker) {
  const start = `<!-- ${marker}:start -->`;
  const end = `<!-- ${marker}:end -->`;
  const startIndex = (body || '').indexOf(start);
  const endIndex = (body || '').indexOf(end);
  if (startIndex === -1 || endIndex === -1 || endIndex <= startIndex) {
    return '';
  }
  return body.slice(startIndex + start.length, endIndex).trim();
}

function extractContextSectionWithPython(issueBody, comments, core) {
  const bodyText = String(issueBody || '').trim();
  if (!bodyText) {
    return '';
  }

  try {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'workflows-context-'));
    const issuePath = path.join(tmpDir, 'issue.md');
    fs.writeFileSync(issuePath, bodyText, 'utf8');

    const commentsPath = path.join(tmpDir, 'comments.json');
    fs.writeFileSync(commentsPath, JSON.stringify(Array.isArray(comments) ? comments : [], null, 2), 'utf8');

    const output = childProcess.execFileSync(
      'python3',
      ['scripts/langchain/context_extractor.py', '--input-file', issuePath, '--comments-file', commentsPath],
      {
        encoding: 'utf8',
        env: {
          ...process.env,
          ISSUE_PR_CONTEXT_WORKFLOW: 'agents-pr-meta-v4',
        },
      },
    );
    return String(output || '').trim();
  } catch (error) {
    if (core && typeof core.warning === 'function') {
      core.warning(`Context extraction failed (python): ${error.message}`);
    }
    return '';
  }
}

function linkifyIssueRefs(text, { owner, repo } = {}) {
  const repoOwner = normalise(owner);
  const repoName = normalise(repo);
  if (!repoOwner || !repoName) {
    return String(text || '');
  }
  const slug = `${repoOwner}/${repoName}`;
  const lines = String(text || '').split(/\r?\n/);
  const linked = lines.map((line) => {
    if (!line || line.includes('](')) {
      return line;
    }
    let updated = line.replace(
      /\b([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)#(\d+)\b/g,
      (_match, ownerRef, repoRef, number) => {
        const url = `https://github.com/${ownerRef}/${repoRef}/issues/${number}`;
        return `[${ownerRef}/${repoRef}#${number}](${url})`;
      }
    );
    updated = updated.replace(
      /(^|[^A-Za-z0-9_])#(\d+)\b/g,
      (_match, prefix, number) => {
        const url = `https://github.com/${slug}/issues/${number}`;
        return `${prefix}[#${number}](${url})`;
      }
    );
    return updated;
  });
  return linked.join('\n');
}

function extractIssueRefsFromText(text) {
  const refs = [];
  const seen = new Set();
  if (!text) {
    return refs;
  }
  const pushRef = (ref) => {
    const key = String(ref || '').toLowerCase();
    if (!key || seen.has(key)) {
      return;
    }
    seen.add(key);
    refs.push(ref);
  };
  const raw = String(text);
  const urlRegex = /https?:\/\/github\.com\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)\/(issues|pull)\/(\d+)/g;
  for (const match of raw.matchAll(urlRegex)) {
    pushRef(`${match[1]}/${match[2]}#${match[4]}`);
  }
  const crossRepoRegex = /\b[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+#\d+\b/g;
  for (const match of raw.matchAll(crossRepoRegex)) {
    pushRef(match[0]);
  }
  const localRegex = /(^|[^A-Za-z0-9_])(#\d+)\b/g;
  for (const match of raw.matchAll(localRegex)) {
    pushRef(match[2]);
  }
  return refs;
}

function augmentContextWithRelatedIssues(contextSection, issueBody) {
  const refs = extractIssueRefsFromText(issueBody);
  if (refs.length === 0) {
    return contextSection;
  }

  const contextText = String(contextSection || '').trim();
  if (!contextText) {
    return [
      '## Context for Agent',
      '',
      '### Related Issues/PRs',
      ...refs.map((ref) => `- ${ref}`),
    ].join('\n').trim();
  }

  const lines = contextText.split(/\r?\n/);
  const headerRegex = /^\s*###\s+Related Issues\/PRs\s*$/i;
  let headerIndex = -1;
  for (let i = 0; i < lines.length; i += 1) {
    if (headerRegex.test(lines[i])) {
      headerIndex = i;
      break;
    }
  }

  if (headerIndex === -1) {
    return [
      contextText,
      '',
      '### Related Issues/PRs',
      ...refs.map((ref) => `- ${ref}`),
    ].join('\n').trim();
  }

  let endIndex = lines.length;
  for (let i = headerIndex + 1; i < lines.length; i += 1) {
    if (/^\s*#{2,3}\s+/.test(lines[i])) {
      endIndex = i;
      break;
    }
  }

  const existingBlock = lines.slice(headerIndex + 1, endIndex).join('\n');
  const existingRefs = new Set(
    extractIssueRefsFromText(existingBlock).map((ref) => ref.toLowerCase())
  );
  const missing = refs.filter((ref) => !existingRefs.has(ref.toLowerCase()));
  if (missing.length === 0) {
    return contextSection;
  }

  const beforeLines = lines.slice(0, endIndex);
  while (beforeLines.length > 0 && beforeLines[beforeLines.length - 1].trim() === '') {
    beforeLines.pop();
  }
  const afterLines = lines.slice(endIndex);
  const updatedLines = beforeLines.concat(missing.map((ref) => `- ${ref}`));
  if (afterLines.length > 0) {
    updatedLines.push('');
    updatedLines.push(...afterLines);
  }
  return updatedLines.join('\n');
}

function buildContextBlock(contextText, { owner, repo } = {}) {
  const trimmed = String(contextText || '').trim();
  if (!trimmed) {
    return '';
  }
  const cleaned = trimmed
    .replace(/<!--\s*context:start\s*-->/gi, '')
    .replace(/<!--\s*context:end\s*-->/gi, '')
    .replace(/<!--\s*Updated WORKFLOW_OUTPUTS\.md context:start\s*-->/gi, '')
    .replace(/<!--\s*Updated WORKFLOW_OUTPUTS\.md context:end\s*-->/gi, '')
    .trim();
  if (!cleaned) {
    return '';
  }
  const linked = linkifyIssueRefs(cleaned, { owner, repo }).trim();
  if (!linked) {
    return '';
  }
  return [
    '<!-- Updated WORKFLOW_OUTPUTS.md context:start -->',
    linked,
    '<!-- Updated WORKFLOW_OUTPUTS.md context:end -->',
  ].join('\n');
}

function isCodeFenceLine(line) {
  return /^\s*(```|~~~)/.test(String(line || ''));
}

function parseCheckboxStates(block) {
  const states = new Map();
  const lines = String(block || '').split(/\r?\n/);
  let inCodeBlock = false;
  for (const line of lines) {
    if (isCodeFenceLine(line)) {
      inCodeBlock = !inCodeBlock;
      continue;
    }
    if (inCodeBlock) {
      continue;
    }
    // Dash and numbered checklist items both carry durable completion state
    // (coverage contract items are commonly authored as "1. [x] ...").
    const match = line.match(/^\s*(?:[-*+]|\d+[.)])\s+\[(x| )\]\s*(.+)$/i);
    if (match) {
      const checked = match[1].toLowerCase() === 'x';
      const text = match[2].trim();
      const normalized = text.replace(/^-\s*/, '').trim().toLowerCase();
      if (normalized && checked) {
        states.set(normalized, true);
      }
    }
  }
  return states;
}

function resolveAgentType({ inputs = {}, env = {}, pr = {} } = {}) {
  const explicit = normalise(inputs.agent_type || inputs.agentType || env.AGENT_TYPE);
  if (explicit) {
    return explicit;
  }
  const labels = Array.isArray(pr.labels) ? pr.labels : [];
  for (const label of labels) {
    const name = typeof label === 'string' ? label : label?.name;
    const trimmed = normalise(name);
    if (!trimmed) {
      continue;
    }
    const match = trimmed.match(/^agent\s*:\s*(.+)$/i);
    if (match && match[1]) {
      return match[1].trim().toLowerCase();
    }
  }
  return '';
}

function prLabelNames(pr = {}) {
  return new Set(
    (Array.isArray(pr.labels) ? pr.labels : [])
      .map((label) => normalise(typeof label === 'string' ? label : label?.name))
      .filter(Boolean),
  );
}

function isReleasePleasePr(pr = {}) {
  const labels = prLabelNames(pr);
  const title = normalise(pr.title);
  const body = normalise(pr.body);
  const headRef = normalise(pr.head?.ref || pr.headRefName);

  return (
    headRef.startsWith('release-please--branches--') ||
    labels.has('autorelease: pending') ||
    /^chore\([^)]*\):\s*release\b/i.test(title) ||
    /\brelease-please\b/i.test(body)
  );
}

/**
 * Merge checkbox states from existingStates into newContent.
 * Only unchecked checklist items in newContent get their state restored.
 * This is intentional: already checked items in newContent preserve their state,
 * while unchecked items can be restored from the previous body state.
 * Numbered items (`1. [ ]`) are included so acceptance-contract lists survive
 * PR-meta refresh the same way dash bullets do.
 */
function mergeCheckboxStates(newContent, existingStates) {
  if (!existingStates || existingStates.size === 0) {
    return newContent;
  }
  const lines = String(newContent || '').split(/\r?\n/);
  // Match unchecked dash or numbered checklist items; checked items preserve state
  const updated = [];
  let inCodeBlock = false;
  for (const line of lines) {
    if (isCodeFenceLine(line)) {
      inCodeBlock = !inCodeBlock;
      updated.push(line);
      continue;
    }
    if (inCodeBlock) {
      updated.push(line);
      continue;
    }
    const match = line.match(/^(\s*)([-*+]|\d+[.)]) \[( )\]\s*(.+)$/);
    if (match) {
      const indent = match[1];
      const bullet = match[2];
      const text = match[4].trim();
      const normalized = text.replace(/^-\s*/, '').trim().toLowerCase();
      if (existingStates.has(normalized)) {
        updated.push(`${indent}${bullet} [x] ${text}`);
        continue;
      }
    }
    updated.push(line);
  }
  return updated.join('\n');
}

/**
 * List of bot logins that report task completion via comments.
 * These bots post checked checkboxes that should be captured and
 * merged into the PR body's Automated Status Summary.
 */
// Bot logins that report task completion.
// Load from registry when available + hardcoded system bots.
let CONNECTOR_BOT_LOGINS = [
  'github-actions[bot]',
  'stranske-keepalive[bot]',
  'agents-workflows-bot[bot]',
];
try {
  const { getAllAutomationLogins } =
    require('./agent_registry.js');
  const logins = getAllAutomationLogins();
  CONNECTOR_BOT_LOGINS = [
    ...logins, ...CONNECTOR_BOT_LOGINS,
  ];
} catch {
  CONNECTOR_BOT_LOGINS.unshift(
    'chatgpt-codex-connector[bot]'
  );
}

// API contract: marker string embedded in existing PR comments
const COMPLETION_COMMENT_MARKER = '<!-- codex-completion-checkpoint -->';
const COMPLETION_WARNING_MARKER = '<!-- completion-author-warning -->';

function normaliseLogin(value) {
  return String(value || '').trim().toLowerCase().replace(/\[bot]$/, '');
}

async function fetchIssueComments(github, owner, repo, prNumber, core) {
  try {
    return await github.paginate(github.rest.issues.listComments, {
      owner,
      repo,
      issue_number: prNumber,
      per_page: 100,
    });
  } catch (error) {
    if (core) {
      core.warning(`Failed to fetch PR comments: ${error.message}`);
    }
    return [];
  }
}

function parseConnectorCheckboxStatesFromComments(comments, core) {
  const states = new Map();
  const allowed = new Set(CONNECTOR_BOT_LOGINS.map(normaliseLogin));
  const connectorComments = Array.isArray(comments)
    ? comments.filter((comment) => allowed.has(normaliseLogin(comment?.user?.login)))
    : [];

  if (connectorComments.length === 0) {
    return states;
  }

  for (const comment of connectorComments) {
    const commentStates = parseCheckboxStates(comment.body);
    for (const [key] of commentStates) {
      states.set(key, true);
    }
  }

  if (states.size > 0 && core) {
    core.info(`Found ${states.size} checked checkbox(es) from connector bot comments`);
  }

  return states;
}

function findUnauthorizedCompletionAuthors(comments) {
  const allowed = new Set(CONNECTOR_BOT_LOGINS.map(normaliseLogin));
  const found = new Map();
  for (const comment of Array.isArray(comments) ? comments : []) {
    const body = String(comment?.body || '');
    if (!body.includes(COMPLETION_COMMENT_MARKER)) {
      continue;
    }
    const rawLogin = String(comment?.user?.login || '').trim();
    const login = normaliseLogin(rawLogin);
    if (!login || allowed.has(login)) {
      continue;
    }
    if (!found.has(login)) {
      found.set(login, rawLogin || login);
    }
  }
  return Array.from(found.values());
}

function buildCompletionAuthorWarningBody(logins, { resolved = false } = {}) {
  const lines = [COMPLETION_WARNING_MARKER];
  if (resolved) {
    lines.push('## ✅ Completion Comment Authors Authorized');
    lines.push('');
    lines.push('No unauthorized completion checkpoint authors were detected in the latest scan.');
    return lines.join('\n');
  }

  lines.push('## ⚠️ Completion Comment Author Not Authorized');
  lines.push('');
  lines.push('The PR has completion checkpoint comments from the following login(s):');
  for (const login of logins) {
    lines.push(`- ${login}`);
  }
  lines.push('');
  lines.push('Automated Status Summary only merges completion checkboxes from authorized bots.');
  lines.push('If this bot should be trusted, add it to `CONNECTOR_BOT_LOGINS` in `agents_pr_meta_update_body.js` (Workflows repo and consumer templates).');
  return lines.join('\n');
}

async function upsertCompletionAuthorWarning({ github, owner, repo, prNumber, comments, unauthorizedLogins, core }) {
  try {
    const list = Array.isArray(unauthorizedLogins) ? unauthorizedLogins.filter(Boolean) : [];
    const existing = (Array.isArray(comments) ? comments : [])
      .find((comment) => comment?.body && comment.body.includes(COMPLETION_WARNING_MARKER));
    const updateComment = async (commentId, body, label) => {
      await withRetries(
        () => github.rest.issues.updateComment({
          owner,
          repo,
          comment_id: commentId,
          body,
        }),
        { description: label, core },
      );
    };
    const createComment = async (body, label) => {
      await withRetries(
        () => github.rest.issues.createComment({
          owner,
          repo,
          issue_number: prNumber,
          body,
        }),
        { description: label, core },
      );
    };

    if (list.length === 0) {
      if (existing) {
        const body = buildCompletionAuthorWarningBody([], { resolved: true });
        await updateComment(existing.id, body, `issues.updateComment #${existing.id}`);
        if (core) {
          core.info('Updated completion author warning comment to resolved state.');
        }
      }
      return;
    }

    const body = buildCompletionAuthorWarningBody(list);
    if (existing) {
      await updateComment(existing.id, body, `issues.updateComment #${existing.id}`);
      if (core) {
        core.info('Updated completion author warning comment.');
      }
      return;
    }

    await createComment(body, `issues.createComment #${prNumber}`);
    if (core) {
      core.info('Posted completion author warning comment.');
    }
  } catch (error) {
    if (core) {
      core.warning(`Failed to upsert completion author warning: ${error.message}`);
    }
  }
}

/**
 * Fetch comments from connector bots and extract checked checkbox states.
 * This enables the keepalive system to detect when agents report task completion.
 * 
 * @param {Object} github - GitHub API client
 * @param {string} owner - Repository owner
 * @param {string} repo - Repository name
 * @param {number} prNumber - Pull request number
 * @param {Object} core - GitHub Actions core object for logging
 * @returns {Promise<Map<string, boolean>>} Map of normalized checkbox text to checked state
 */
async function fetchConnectorCheckboxStates(github, owner, repo, prNumber, core) {
  const comments = await fetchIssueComments(github, owner, repo, prNumber, core);
  return parseConnectorCheckboxStatesFromComments(comments, core);
}

/**
 * Strip PR template content that appears before the first managed marker.
 * This handles the case where GitHub prepends PULL_REQUEST_TEMPLATE.md content
 * when a PR is created via the API or UI for agent-managed branches.
 * 
 * @param {string} body - PR body that may contain template content
 * @returns {string} Body with only an unfilled template prefix stripped
 */
function stripPrTemplateContent(body) {
  if (!body) return '';
  
  // Look for the first managed marker (preamble or status summary)
  const preambleStart = body.indexOf('<!-- pr-preamble:start -->');
  const statusStart = body.indexOf('<!-- auto-status-summary:start -->');
  
  // Find the earliest marker
  let firstMarkerIndex = -1;
  if (preambleStart !== -1 && statusStart !== -1) {
    firstMarkerIndex = Math.min(preambleStart, statusStart);
  } else if (preambleStart !== -1) {
    firstMarkerIndex = preambleStart;
  } else if (statusStart !== -1) {
    firstMarkerIndex = statusStart;
  }
  
  // Remove only a positively identified empty template skeleton. Authored prose,
  // filled Summary/Testing sections and reviewer work survive regardless of lists.
  if (firstMarkerIndex > 0) {
    const prefix = stripPrTemplateControls(body.slice(0, firstMarkerIndex));
    const visible = prefix.replace(/<!--[\s\S]*?-->/g, '');
    const lines = visible.split('\n').map((line) => line.trim()).filter(Boolean);
    const skeleton = stripPrTemplateControls(PR_TEMPLATE_SKELETON_LINES.join('\n'))
      .split('\n').map((line) => line.trim()).filter(Boolean);
    // A partial heading or a rearranged/repeated skeleton can be authored text.
    // Require the entire template after removing its choice controls.
    const isUnfilledTemplate = lines.length === skeleton.length &&
      lines.every((line, index) => line === skeleton[index]);
    return isUnfilledTemplate ? body.slice(firstMarkerIndex) : prefix + body.slice(firstMarkerIndex);
  }
  
  return body;
}

function upsertBlock(body, marker, replacement) {
  const start = `<!-- ${marker}:start -->`;
  const end = `<!-- ${marker}:end -->`;

  const startIndex = body.indexOf(start);
  const endIndex = body.indexOf(end);
  if (startIndex !== -1 && endIndex !== -1 && endIndex > startIndex) {
    // Replace the first marker pair in place
    let result = `${body.slice(0, startIndex)}${replacement}${body.slice(endIndex + end.length)}`;

    // Remove any duplicate marker pairs left by concurrent writers
    let hadDuplicates = false;
    let limit = 10;
    while (limit-- > 0) {
      const dupStart = result.indexOf(start, startIndex + replacement.length);
      const dupEnd = result.indexOf(end, dupStart + start.length);
      if (dupStart !== -1 && dupEnd !== -1 && dupEnd > dupStart) {
        result = `${result.slice(0, dupStart)}${result.slice(dupEnd + end.length)}`;
        hadDuplicates = true;
      } else {
        break;
      }
    }

    // Collapse triple+ newlines left by removed blocks
    return hadDuplicates ? result.replace(/\n{3,}/g, '\n\n') : result;
  }

  const trimmed = body.trimEnd();
  const prefix = trimmed ? `${trimmed}\n\n` : '';
  return `${prefix}${replacement}`;
}

// ========== API Helpers ==========

/**
 * Simple retry wrapper with linear backoff for general API errors.
 * 
 * Note: api-helpers.js now has `withBackoff` which handles all transient errors
 * (not just rate limits) with exponential backoff. This function uses linear delay
 * which may be preferred for specific use cases in PR body updates.
 * 
 * @param {Function} fn - Async function to retry
 * @param {Object} [options] - Retry configuration options
 * @param {number} [options.attempts=3] - Number of attempts
 * @param {number} [options.delayMs=1000] - Base delay between attempts in ms
 * @param {string} [options.description] - Label for logging
 * @param {Object} [options.core] - GitHub Actions core object for logging
 * @returns {Promise<any>} Result of the function call
 */
async function withRetries(fn, options = {}) {
  const baseAttempts = Number(options.attempts) || 3;
  const baseDelay = Number(options.delayMs) || 1000;
  const label = options.description || 'operation';
  const core = options.core;
  let lastError;
  let rateLimitDetected = false;
  
  // Rate limits get more attempts and longer delays
  const maxAttempts = baseAttempts;
  
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      return await fn();
    } catch (error) {
      lastError = error;
      const status = error && typeof error.status === 'number' ? error.status : null;
      const message = error instanceof Error ? error.message : String(error);
      const messageLower = message.toLowerCase();
      const headers = error?.response?.headers || {};
      const remainingRaw = headers['x-ratelimit-remaining'] ?? headers['X-RateLimit-Remaining'];
      const resetRaw = headers['x-ratelimit-reset'] ?? headers['X-RateLimit-Reset'];
      const remaining = Number(remainingRaw);
      const reset = Number(resetRaw);
      
      // Detect rate limits by headers OR message content
      const isRateLimitByHeader = status === 403 && Number.isFinite(remaining) && remaining <= 0;
      const isRateLimitByMessage = (status === 403 || status === 429) && 
        (messageLower.includes('rate limit') || messageLower.includes('abuse detection'));
      const isRateLimit = isRateLimitByHeader || isRateLimitByMessage || status === 429;
      
      if (isRateLimit && !rateLimitDetected) {
        rateLimitDetected = true;
        if (core) core.warning(`Rate limit detected for ${label}. Will retry with extended delays.`);
      }
      
      const retryable = !status || status >= 500 || isRateLimit;
      
      if (!retryable || attempt === maxAttempts) {
        if (isRateLimit) {
          throw new RateLimitError(message, { status, remaining, reset });
        }
        if (core) core.error(`Failed ${label}: ${message}`);
        throw error;
      }
      
      let delay = baseDelay * attempt;
      if (isRateLimit) {
        // For rate limits, use exponential backoff with longer max delay
        if (Number.isFinite(reset)) {
          const nowSeconds = Math.floor(Date.now() / 1000);
          const waitMs = Math.max((reset - nowSeconds) * 1000 + 500, delay);
          delay = Math.min(waitMs, 120000); // Up to 2 minutes for rate limits
        } else {
          // No reset header - use exponential backoff
          delay = Math.min(baseDelay * Math.pow(2, attempt - 1), 60000);
        }
        if (core) core.warning(`Rate limit hit for ${label}; waiting ${delay}ms before retrying (attempt ${attempt + 1}/${maxAttempts}).`);
      } else {
        if (core) core.warning(`Retrying ${label} after ${delay}ms (attempt ${attempt + 1}/${maxAttempts}) due to ${status || 'error'}`);
      }
      await sleep(delay);
    }
  }
  throw lastError;
}

function isRateLimitError(error) {
  if (!error) {
    return false;
  }
  // Preserve the module-local RateLimitError sentinel; delegate everything
  // else to the centralized predicate in error_classifier.js.
  if (error instanceof RateLimitError) {
    return true;
  }
  return classifyRateLimitError(error);
}

// ========== Status Block Functions ==========

function iconForStatus(status) {
  switch (status) {
    case 'success': return '✅';
    case 'skipped': return '⏭️';
    case 'cancelled': return '⏹️';
    case 'timed_out': return '⏱️';
    case 'failure': return '❌';
    case 'neutral': return '⚪';
    case 'pending':
    case 'waiting':
    case 'queued':
    case 'requested': return '⏳';
    default: return '❔';
  }
}

function friendlyStatus(status) {
  return (status || 'unknown').replace(/_/g, ' ');
}

function combineStatus(run) {
  if (!run) {
    return {icon: '❔', label: 'unknown'};
  }
  if (run.conclusion) {
    const normalized = run.conclusion.toLowerCase();
    return {icon: iconForStatus(normalized), label: friendlyStatus(normalized)};
  }
  if (run.status) {
    const normalized = run.status.toLowerCase();
    return {icon: iconForStatus(normalized), label: friendlyStatus(normalized)};
  }
  return {icon: '❔', label: 'unknown'};
}

function selectLatestWorkflows(runs) {
  const latest = new Map();
  for (const run of runs) {
    const name = run.name || 'Unnamed workflow';
    const key = name.toLowerCase();
    const existing = latest.get(key);
    if (!existing) {
      latest.set(key, run);
      continue;
    }
    if (new Date(run.created_at) > new Date(existing.created_at)) {
      latest.set(key, run);
    }
  }
  return latest;
}

const SELF_OBSERVING_WORKFLOW_NAMES = new Set([
  'agents pr meta manager',
  'agents pr event hub',
  'pr 46 dependency repair contract',
]);

const SELF_OBSERVING_WORKFLOW_PATHS = new Set([
  '.github/workflows/agents-pr-meta-v4.yml',
  '.github/workflows/agents-80-pr-event-hub.yml',
  '.github/workflows/pr-46-dependency-repair-contract.yml',
]);

const DEPENDENCY_CONTRACT_NAME = 'PR 46 Dependency Repair Contract';

function isDependencyContractRun(run) {
  return String(run?.name || '').trim().toLowerCase() === DEPENDENCY_CONTRACT_NAME.toLowerCase()
    || String(run?.path || '').trim().split('@')[0].toLowerCase()
      === '.github/workflows/pr-46-dependency-repair-contract.yml';
}

function isSelfObservingWorkflowRun(run) {
  const name = String(run?.name || '').trim().toLowerCase();
  const workflowPath = String(run?.path || '').trim().split('@')[0].toLowerCase();
  return SELF_OBSERVING_WORKFLOW_NAMES.has(name)
    || SELF_OBSERVING_WORKFLOW_PATHS.has(workflowPath);
}

function filterWorkflowRunsForStatus(workflowRuns) {
  const filtered = new Map();
  for (const [key, run] of workflowRuns || new Map()) {
    if (isDependencyContractRun(run)) {
      // PR 46 validates provenance as well as observing body edits. Keep its
      // last completed result, but never echo the run URL that caused an edit.
      if (run.status === 'completed' && run.conclusion) {
        filtered.set(DEPENDENCY_CONTRACT_NAME.toLowerCase(), {
          ...run, name: DEPENDENCY_CONTRACT_NAME, html_url: '',
        });
      }
    } else if (!isSelfObservingWorkflowRun(run)) {
      filtered.set(key, run);
    }
  }
  return filtered;
}

async function collectStatusWorkflowRuns({github, owner, repo, headSha, core}) {
  // Without an implementation head, neither endpoint can provide exact-head evidence.
  if (!normalise(headSha)) return new Map();
  const response = await withRetries(
    () => github.rest.actions.listWorkflowRunsForRepo({
      owner, repo, head_sha: headSha, per_page: 100,
    }),
    {description: 'list workflow runs', core},
  );
  const exactRuns = (response.data.workflow_runs || []).filter(run => run.head_sha === headSha);
  const runs = filterWorkflowRunsForStatus(selectLatestWorkflows(exactRuns.filter(run =>
    !isDependencyContractRun(run) || (run.status === 'completed' && run.conclusion),
  ).map(run => isDependencyContractRun(run) ? {...run, name: DEPENDENCY_CONTRACT_NAME} : run)));
  if (exactRuns.some(isDependencyContractRun) && !runs.has(DEPENDENCY_CONTRACT_NAME.toLowerCase())) {
    // A new body edit starts PR 46 again. Resolve only the last completed
    // exact-head result so its pending/completed cycle cannot retrigger itself.
    try {
      const contractResponse = await withRetries(
        () => github.rest.actions.listWorkflowRuns({
          owner, repo, workflow_id: 'pr-46-dependency-repair-contract.yml',
          head_sha: headSha, status: 'completed', per_page: 1,
        }),
        {description: 'recover completed dependency contract', core, attempts: 1},
      );
      const completed = filterWorkflowRunsForStatus(selectLatestWorkflows(
        (contractResponse.data.workflow_runs || []).filter(run =>
          run.head_sha === headSha && isDependencyContractRun(run),
        ),
      ));
      for (const [key, run] of completed) runs.set(key, run);
    } catch (error) {
      if (error?.status !== 404) throw error;
      core?.warning('Dependency contract workflow unavailable; consult PR checks.');
    }
  }
  if (!runs.has('gate')) {
    // Metadata-only edited events can fill the latest page. Recover the real
    // exact-head Gate directly rather than paging through thousands of observers.
    try {
      const gateResponse = await withRetries(
        () => github.rest.actions.listWorkflowRuns({
          owner, repo, workflow_id: 'pr-00-gate.yml', head_sha: headSha, per_page: 1,
        }),
        {description: 'recover exact-head Gate', core, attempts: 1},
      );
      for (const run of gateResponse.data.workflow_runs || []) {
        if (run.head_sha === headSha && String(run.name || '').toLowerCase() === 'gate') {
          runs.set('gate', run);
        }
      }
    } catch (error) {
      if (error?.status !== 404) throw error;
      core?.warning('Gate workflow unavailable; leaving its status unknown.');
    }
  }
  return runs;
}

function fallbackChecklist(message) {
  return `- [ ] ${message}`;
}

function issueLabelNames(issue = {}) {
  return Array.isArray(issue.labels)
    ? issue.labels.map((label) => String(typeof label === 'string' ? label : label?.name || '').trim())
    : [];
}

function isCampaignIssue(issue = {}) {
  const labels = new Set(issueLabelNames(issue));
  return labels.has('campaign:sync-dependabot') || labels.has('campaign:active');
}

function isGoalDriftIssue(issue = {}) {
  return issueLabelNames(issue).includes('goal-drift');
}

// Workflows #6318 — keep open until hosted-runner A3/A4 evidence is complete.
const RUNNER_WORKFLOW_TRACKING_ISSUE = 6318;
const RUNNER_WORKFLOW_TRACKING_REPO = 'stranske/Workflows';

function isRunnerWorkflowTrackingIssue(issueNumber, owner, repo) {
  if (issueNumber !== RUNNER_WORKFLOW_TRACKING_ISSUE) {
    return false;
  }
  const full = `${String(owner || '').trim()}/${String(repo || '').trim()}`;
  return full.toLowerCase() === RUNNER_WORKFLOW_TRACKING_REPO.toLowerCase();
}

function fetchRunnerWorkflowPreambleClosureAllowed(issueNumber, owner, repo, core) {
  if (!isRunnerWorkflowTrackingIssue(issueNumber, owner, repo)) {
    return undefined;
  }
  const python = process.env.PYTHON || 'python3';
  const repoRoot = path.resolve(__dirname, '../..');
  try {
    const output = childProcess.execFileSync(
      python,
      ['-m', 'scripts.keepalive.runner_workflow_evidence', 'preamble-check'],
      {
        encoding: 'utf8',
        cwd: repoRoot,
        env: { ...process.env, PYTHONPATH: repoRoot },
      },
    );
    const parsed = JSON.parse(String(output || '').trim());
    return parsed.closure_allowed === true;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    core?.warning?.(
      `Runner workflow closure readiness unavailable; preamble will not close #${issueNumber}: ${message}`,
    );
    return false;
  }
}

function buildSourceContextRepairCommentBody(prNumber) {
  return [
    '<!-- missing-issue-warning -->',
    '### Workflow source needed',
    '',
    `PR #${prNumber} needs either a linked GitHub issue or one valid non-issue Workflow Source before PR metadata automation can manage it safely.`,
    '',
    'Please do one of:',
    '',
    '- Add `<!-- meta:issue:123 -->` or a normal `Closes #123` / `Related to #123` line.',
    '- Check one `Workflow Source` option in the PR body.',
    '- Add a hidden marker such as `<!-- workflow-source:local_request -->`, `<!-- workflow-source:manual_remote -->`, `<!-- workflow-source:review_followup -->`, `<!-- workflow-source:sync_campaign -->`, or `<!-- workflow-source:dependabot -->`.',
    '- Add a workflow source label such as `workflow:source-direct-pr`, `workflow:source-local-request`, `workflow:source-review-followup`, `workflow:source-sync`, or `workflow:no-automation`.',
    '',
    'Once a valid source is present, this warning will not be reposted.',
  ].join('\n');
}

async function updateIssueCommentWithRetry({ github, owner, repo, commentId, body, core }) {
  return withRetries(
    () => github.rest.issues.updateComment({
      owner,
      repo,
      comment_id: commentId,
      body,
    }),
    { description: `issues.updateComment #${commentId}`, core },
  );
}

async function createIssueCommentWithRetry({ github, owner, repo, issueNumber, body, core }) {
  return withRetries(
    () => github.rest.issues.createComment({
      owner,
      repo,
      issue_number: issueNumber,
      body,
    }),
    { description: `issues.createComment #${issueNumber}`, core },
  );
}

function buildSourceContextResolvedCommentBody(prNumber, sourceContext) {
  const hasLinkedIssue = Boolean(sourceContext?.issueNumber);
  const issueRequired = Boolean(sourceContext?.requiresIssue || sourceContext?.sourceType === SOURCE_TYPES.GITHUB_ISSUE);
  return [
    '<!-- missing-issue-warning -->',
    '### Workflow source detected',
    '',
    `PR #${prNumber} now has valid workflow source context (${formatSourceContextForLog(sourceContext)}).`,
    '',
    hasLinkedIssue
      ? 'A linked GitHub issue is present for this PR.'
      : issueRequired
        ? 'A linked GitHub issue is required but was not detected for this PR.'
        : 'No linked GitHub issue is required for this PR.',
  ].join('\n');
}

function parseHtmlMarker(body, name) {
  const pattern = new RegExp(`<!--\\s*${name}\\s*:\\s*([\\s\\S]*?)\\s*-->`, 'i');
  const match = String(body || '').match(pattern);
  return match ? String(match[1] || '').trim() : '';
}

function resolveExplicitNonIssueWorkflowSourceContext(pr = {}) {
  const body = String(pr.body || '');
  const sourceType = normalizeSourceType(parseHtmlMarker(body, 'workflow-source'));
  if (
    !VALID_SOURCE_TYPES.has(sourceType)
    || sourceType === SOURCE_TYPES.GITHUB_ISSUE
    || sourceType === SOURCE_TYPES.UNKNOWN
  ) {
    return null;
  }

  const sourceRef = parseHtmlMarker(body, 'workflow-source-ref');
  const lifecycle = parseHtmlMarker(body, 'workflow-lifecycle');
  const automation = parseHtmlMarker(body, 'workflow-automation');
  return {
    sourceType,
    issueNumber: null,
    sourceRef,
    lifecycle,
    automation,
    isKnown: true,
    isValid: true,
    isExplicit: true,
    requiresIssue: false,
  };
}

function extractExplicitIssueSyncNumbers(pr = {}) {
  const issueNumbers = new Set();
  for (const text of [pr.title, pr.body]) {
    for (const issueNumber of extractIssueNumbersFromText(text)) {
      issueNumbers.add(issueNumber);
    }
  }
  return issueNumbers;
}

function hasExplicitIssueSyncReference(pr = {}) {
  return extractExplicitIssueSyncNumbers(pr).size > 0;
}

function resolveNonIssueWorkflowSourceContextForBodySync(pr = {}, issueNumber = null) {
  const explicitNonIssueSourceContext = resolveExplicitNonIssueWorkflowSourceContext(pr);
  if (!explicitNonIssueSourceContext) {
    return null;
  }
  const closingIntentNumbers = new Set();
  for (const text of [pr.title, pr.body]) {
    for (const number of extractClosingIssueNumbersFromText(text)) {
      closingIntentNumbers.add(number);
    }
    for (const match of String(text || '').matchAll(/<!--\s*meta:issue:([0-9]+)\s*-->/gi)) {
      closingIntentNumbers.add(Number.parseInt(match[1], 10));
    }
  }
  const targetIssueNumber = Number.parseInt(issueNumber, 10);
  if (
    closingIntentNumbers.size > 0 &&
    (!Number.isFinite(targetIssueNumber) ||
      targetIssueNumber <= 0 ||
      closingIntentNumbers.has(targetIssueNumber))
  ) {
    return null;
  }
  return explicitNonIssueSourceContext;
}

async function resolveSourceContextRepairComment({
  github,
  owner,
  repo,
  prNumber,
  comments,
  sourceContext,
  core,
}) {
  const marker = '<!-- missing-issue-warning -->';
  const existingWarning = comments.find((c) => c.body && c.body.includes(marker));
  if (!existingWarning) {
    return false;
  }

  const resolvedBody = buildSourceContextResolvedCommentBody(prNumber, sourceContext);
  if (existingWarning.body === resolvedBody) {
    core?.info?.(`Workflow source repair comment already resolved (id: ${existingWarning.id})`);
    return false;
  }

  await updateIssueCommentWithRetry({
    github,
    owner,
    repo,
    commentId: existingWarning.id,
    body: resolvedBody,
    core,
  });
  core?.info?.(`Resolved workflow source repair comment (id: ${existingWarning.id})`);
  return true;
}

// Regions where GitHub does not read closing keywords: fenced code, HTML comments
// and inline code. An inline span cannot run across a blank line or a new list
// item, heading or quote, so a stray backtick cannot hide a later directive.
const NON_CLOSING_MARKDOWN = [
  '^ {0,3}(?<fence>`{3,}(?=[^`\\n]*$)|~{3,})[^\\n]*(?:\\n(?! {0,3}\\k<fence>[`~]*[ \\t]*\\r?$)[^\\n]*)*(?:\\n[^\\n]*)?',
  '<!--[\\s\\S]*?-->',
  '(?<!`)(?<ticks>`+)(?!`)(?:(?!\\n[ \\t]*(?:\\r?\\n|[-*+>#]|\\d+[.)]))[\\s\\S])*?(?<!`)\\k<ticks>(?!`)',
].join('|');
const ISSUE_REFERENCE = '(?:(?:[\\w.-]+\\/[\\w.-]+)?#|GH-)\\d+\\b';
// GitHub ignores negation ("do not close #1" closes #1) and honours linked
// references ("closes [#1](url)"), so both count as directives here.
const CLOSING_DIRECTIVE = '(?<![A-Za-z0-9])(?<verb>(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)[*_: \\t]+)'
  + `(?:\\[(?<linked>${ISSUE_REFERENCE})\\]\\([^)\\s]*\\)|(?<plain>${ISSUE_REFERENCE})`
  + '|(?<url>https?:\\/\\/github\\.com\\/[\\w.-]+\\/[\\w.-]+\\/issues\\/\\d+(?![\\w/#?-])))';

/**
 * Put the issue reference of each closing directive in a code span, which GitHub
 * does not link or close. With `target`, only directives for that issue change.
 */
function neutralizeClosingDirectives(text, target = null) {
  const pattern = new RegExp(`${NON_CLOSING_MARKDOWN}|${CLOSING_DIRECTIVE}`, 'gim');
  return String(text || '').replace(pattern, (...args) => {
    const { verb, linked, plain, url } = args.at(-1);
    if (!verb) {
      return args[0];
    }
    const reference = linked || plain || url;
    if (target) {
      const [, slug, number] = reference.match(/^(?:https?:\/\/github\.com\/)?(?:([\w.-]+\/[\w.-]+?)(?:#|\/issues\/)|#|GH-)(\d+)$/i);
      const targetSlug = `${target.owner}/${target.repo}`.toLowerCase();
      if (Number(number) !== target.issueNumber || (slug && slug.toLowerCase() !== targetSlug)) {
        return args[0];
      }
    }
    return `${verb}\`${reference}\``;
  });
}

function buildPreamble(sections) {
  const lines = ['<!-- pr-preamble:start -->'];
  
  // Add reference to source issue if available
  if (sections.issueNumber) {
    // Omitted provenance keeps the legacy helper API's closing behavior.
    const relationOnly = ['mention', 'title'].includes(sections.via);
    const marker = relationOnly ? 'meta:related-issue' : 'meta:issue';
    lines.push(`<!-- ${marker}:${sections.issueNumber} -->`);
    lines.push(`> **Source:** Issue #${sections.issueNumber}`, '');
    if (relationOnly) {
      lines.push(`Related to #${sections.issueNumber}`, '');
    } else if (isCampaignIssue(sections.sourceIssue)) {
      lines.push(`Related to campaign issue #${sections.issueNumber}`, '');
    } else if (isGoalDriftIssue(sections.sourceIssue)) {
      lines.push(`Refs #${sections.issueNumber}`, '');
    } else if (
      isRunnerWorkflowTrackingIssue(sections.issueNumber, sections.owner, sections.repo)
      && sections.runnerWorkflowClosureAllowed !== true
    ) {
      lines.push(`Refs #${sections.issueNumber}`, '');
    } else {
      lines.push(`Closes #${sections.issueNumber}`, '');
    }
  }
  
  if (sections.summary && sections.summary.trim()) {
    lines.push('## Summary', sections.summary, '');
  }
  
  if (sections.testing && sections.testing.trim()) {
    lines.push('## Testing', sections.testing, '');
  }
  
  if (sections.ci && sections.ci.trim()) {
    lines.push('## CI readiness', sections.ci, '');
  }
  
  lines.push('<!-- pr-preamble:end -->');
  return lines.join('\n');
}

function buildStatusBlock({scope, contextSection, tasks, acceptance, headSha, workflowRuns, requiredChecks, existingBody, connectorStates, core, agentType, owner, repo}) {
  const statusLines = ['<!-- auto-status-summary:start -->', '## Automated Status Summary'];
  const isCliAgent = Boolean(agentType && String(agentType).trim());
  const statusWorkflowRuns = filterWorkflowRunsForStatus(workflowRuns);

  const existingBlock = extractBlock(existingBody || '', 'auto-status-summary');
  const existingStates = parseCheckboxStates(existingBlock);
  const contextBlock = buildContextBlock(contextSection, { owner, repo });
  
  // Merge existing PR body states with connector bot comment states
  // Connector states take precedence (they represent actual completion signals from agents)
  const mergedStates = new Map(existingStates);
  if (connectorStates && connectorStates.size > 0) {
    for (const [key, value] of connectorStates) {
      if (value) {
        mergedStates.set(key, true);
      }
    }
    if (core) {
      core.info(`Merged ${connectorStates.size} connector checkbox state(s) with ${existingStates.size} existing state(s) → ${mergedStates.size} total`);
    }
  } else if (existingStates.size > 0 && core) {
    core.info(`Preserving ${existingStates.size} checked item(s) from existing status summary`);
  }
  // Checkbox state is keyed by task text. Older bodies and agent comments carry the
  // original wording, so key it by the neutralized wording as well.
  for (const key of [...mergedStates.keys()]) {
    mergedStates.set(neutralizeClosingDirectives(key), true);
  }

  statusLines.push('#### Scope');
  // Scope is informational, not actionable - don't force checkbox format
  // Use italicized placeholder if missing, otherwise preserve original scope text
  let scopeFormatted = scope ? scope.trim() : '_Scope section missing from source issue._';
  // Copied issue text must not close anything; only the preamble may.
  statusLines.push(neutralizeClosingDirectives(scopeFormatted));
  statusLines.push('');

  if (contextBlock) {
    statusLines.push(neutralizeClosingDirectives(contextBlock));
    statusLines.push('');
  }

  statusLines.push('#### Tasks');
  const tasksNormalized = tasks ? coalesceWrappedChecklist(tasks) : '';
  let tasksFormatted = tasksNormalized
    ? ensureChecklist(tasksNormalized)
    : fallbackChecklist('Tasks section missing from source issue.');
  tasksFormatted = mergeCheckboxStates(neutralizeClosingDirectives(tasksFormatted), mergedStates);
  statusLines.push(tasksFormatted);
  statusLines.push('');

  statusLines.push('#### Acceptance criteria');
  const acceptanceNormalized = acceptance ? coalesceWrappedChecklist(acceptance) : '';
  let acceptanceFormatted = acceptanceNormalized
    ? ensureChecklist(acceptanceNormalized)
    : fallbackChecklist('Acceptance criteria section missing from source issue.');
  acceptanceFormatted = mergeCheckboxStates(neutralizeClosingDirectives(acceptanceFormatted), mergedStates);
  statusLines.push(acceptanceFormatted);
  statusLines.push('');

  if (!isCliAgent) {
    statusLines.push(`**Head SHA:** ${headSha}`);

    const latestRuns = Array.from(statusWorkflowRuns.values()).filter(run => !isDependencyContractRun(run)).sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
    let latestLine = '—';
    if (latestRuns.length > 0) {
      const gate = latestRuns.find((run) => (run.name || '').toLowerCase() === 'gate');
      const chosen = gate || latestRuns[0];
      const status = combineStatus(chosen);
      latestLine = `${status.icon} ${status.label} — ${chosen.name}`;
    }
    statusLines.push(`**Latest Runs:** ${latestLine}`);

    const requiredParts = [];
    for (const name of requiredChecks) {
      const run = Array.from(statusWorkflowRuns.values()).find((item) => (item.name || '').toLowerCase() === name.toLowerCase());
      if (!run) {
        requiredParts.push(SELF_OBSERVING_WORKFLOW_NAMES.has(name.toLowerCase())
          ? `${name}: reported separately in PR checks`
          : `${name}: ⏸️ not started`);
      } else {
        const status = combineStatus(run);
        requiredParts.push(`${name}: ${status.icon} ${status.label}${isDependencyContractRun(run) ? ' (last completed; current run in PR checks)' : ''}`);
      }
    }
    statusLines.push(`**Required:** ${requiredParts.length > 0 ? requiredParts.join(', ') : '—'}`);
    statusLines.push('');

    const table = ['| Workflow / Job | Result | Logs |', '|----------------|--------|------|'];
    const runs = Array.from(statusWorkflowRuns.values()).sort((a, b) => (a.name || '').localeCompare(b.name || ''));

    if (runs.length === 0) {
      table.push('| _(no workflow runs yet for this commit)_ | — | — |');
    } else {
      for (const run of runs) {
        const status = combineStatus(run);
        const link = isDependencyContractRun(run)
          ? 'Last completed result; current run in PR checks'
          : run.html_url ? `[View run](${run.html_url})` : '—';
        table.push(`| ${run.name || 'Unnamed workflow'} | ${status.icon} ${status.label} | ${link} |`);
      }
    }

    statusLines.push(...table);
  }
  statusLines.push('<!-- auto-status-summary:end -->');

  return statusLines.join('\n');
}

async function fetchRequiredChecks(github, owner, repo, baseRef, core) {
  const qualified = baseRef.startsWith('refs/') ? baseRef : `refs/heads/${baseRef}`;
  try {
    const result = await withRetries(
      () => github.graphql(
        `query($owner: String!, $repo: String!, $qualified: String!) {
          repository(owner: $owner, name: $repo) {
            ref(qualifiedName: $qualified) {
              branchProtectionRule {
                requiresStatusChecks
                requiredStatusCheckContexts
              }
            }
          }
        }`,
        {owner, repo, qualified},
      ),
      {description: 'branch protection graphql', core},
    );
    const rule = result?.repository?.ref?.branchProtectionRule;
    if (rule && rule.requiresStatusChecks && Array.isArray(rule.requiredStatusCheckContexts)) {
      return rule.requiredStatusCheckContexts.filter((item) => typeof item === 'string' && item.trim());
    }
  } catch (error) {
    const status = error && typeof error.status === 'number' ? error.status : null;
    if (status === 403) {
      if (core) core.info('Branch protection lookup unauthorized; skipping required check enrichment.');
      return [];
    }
    if (core) core.info(`Branch protection lookup failed: ${error.message}`);
  }
  return [];
}

// ========== PR Discovery ==========

async function discoverPr({github, context, core, inputs}) {
  const {owner, repo} = context.repo;
  
  if (context.eventName === 'workflow_dispatch') {
    const prNumber = inputs?.pr_number || '';
    if (prNumber && prNumber.trim()) {
      const num = Number.parseInt(prNumber.trim(), 10);
      if (!Number.isNaN(num)) {
        core.info(`Manual trigger: using PR #${num}`);
        const response = await withRetries(
          () => github.rest.pulls.get({owner, repo, pull_number: num}),
          {description: `pulls.get #${num}`, core},
        );
        return {number: num, headSha: response.data.head.sha};
      }
    }
    core.warning('workflow_dispatch without valid pr_number; skipping');
    return null;
  }

  if (context.eventName === 'pull_request') {
    const pr = context.payload.pull_request;
    return {number: pr.number, headSha: pr.head.sha};
  }

  if (context.eventName === 'workflow_run') {
    const run = context.payload.workflow_run;
    if (!run || run.event !== 'pull_request') {
      core.info('Workflow run not associated with a pull request.');
      return null;
    }

    const headSha = run.head_sha || '';
    const directMatch = Array.isArray(run.pull_requests)
      ? run.pull_requests.find((item) => item && item.head_sha === headSha) || run.pull_requests.find((item) => item && item.head_sha)
      : null;

    if (directMatch) {
      return { number: Number(directMatch.number), headSha: directMatch.head_sha || headSha };
    }

    if (headSha) {
      try {
        const { data } = await withRetries(
          () => github.rest.repos.listPullRequestsAssociatedWithCommit({ owner, repo, commit_sha: headSha }),
          { description: `list pull requests for ${headSha.slice(0, 7)}`, core },
        );

        const pr = Array.isArray(data) ? data.find((entry) => entry && entry.number) : null;
        if (pr) {
          return { number: pr.number, headSha };
        }
      } catch (error) {
        core.warning(`Failed to resolve PR for head ${headSha}: ${error.message}`);
      }
    }

    core.info('Unable to match workflow_run payload to a PR.');
    return null;
  }

  return null;
}

// ========== Main Entry Point ==========

async function run({github: rawGithub, context, core, inputs}) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  try {
    const {owner, repo} = context.repo;
  // Support dual-checkout pattern: WORKFLOWS_SCRIPTS_PATH points to where the
  // Workflows repo scripts are, or fall back to the workspace root
  const scriptsBase = process.env.WORKFLOWS_SCRIPTS_PATH || process.env.GITHUB_WORKSPACE || process.cwd();
  
  // Load external helper scripts
  let parseScopeTasksAcceptanceSections;

  try {
    const parserPath = path.resolve(scriptsBase, '.github/scripts/issue_scope_parser.js');

    if (!fs.existsSync(parserPath)) {
      throw new Error(`Parser script not found at ${parserPath}`);
    }

    parseScopeTasksAcceptanceSections = require(parserPath).parseScopeTasksAcceptanceSections;
    
    if (typeof parseScopeTasksAcceptanceSections !== 'function') {
      throw new Error('parseScopeTasksAcceptanceSections is not exported from parser script');
    }
  } catch (error) {
    core.setFailed(`Failed to load required scripts: ${error.message}`);
    return;
  }

  const prInfo = await discoverPr({github, context, core, inputs});
  if (!prInfo) {
    core.info('No pull request context detected; skipping update.');
    return;
  }

  const prResponse = await withRetries(
    () => github.rest.pulls.get({owner, repo, pull_number: prInfo.number}),
    {description: `pulls.get #${prInfo.number}`, core},
  );
  const pr = prResponse.data;

  if (pr.state === 'closed') {
    core.info(`Pull request #${pr.number} is closed; skipping update.`);
    return;
  }

  if (prInfo.headSha && pr.head && pr.head.sha && pr.head.sha !== prInfo.headSha) {
    core.info(`Skipping update for PR #${pr.number} because workflow run head ${prInfo.headSha} does not match current head ${pr.head.sha}.`);
    return;
  }

  if (isReleasePleasePr(pr)) {
    core.info(`PR #${pr.number} is a release-please PR; skipping issue-sourced PR body sync.`);
    return;
  }

  const sourceContext = resolvePrSourceContext(pr);
  const issueNumber = sourceContext.issueNumber;
  if (sourceContext.noAutomation) {
    core.info(
      `PR #${pr.number} has automation disabled (${formatSourceContextForLog(sourceContext)}); skipping PR body update.`,
    );
    if (sourceContext.isValid && (!sourceContext.requiresIssue || sourceContext.issueNumber)) {
      try {
        const comments = await github.paginate(github.rest.issues.listComments, {
          owner,
          repo,
          issue_number: pr.number,
        });
        await resolveSourceContextRepairComment({
          github,
          owner,
          repo,
          prNumber: pr.number,
          comments,
          sourceContext,
          core,
        });
      } catch (error) {
        core.warning(`Failed to resolve workflow source repair comment: ${error.message}`);
      }
    } else {
      core.warning(
        `PR #${pr.number} has automation disabled but lacks valid non-issue workflow source context (${formatSourceContextForLog(sourceContext)}); leaving repair comment unresolved.`,
      );
    }
    return;
  }

  const explicitNonIssueSourceContext = resolveNonIssueWorkflowSourceContextForBodySync(pr, issueNumber);
  if (explicitNonIssueSourceContext) {
    core.info(
      `PR #${pr.number} has explicit non-issue workflow source context (${formatSourceContextForLog(explicitNonIssueSourceContext)}); skipping issue-sourced body sync.`,
    );
    try {
      const comments = await github.paginate(github.rest.issues.listComments, {
        owner,
        repo,
        issue_number: pr.number,
      });
      await resolveSourceContextRepairComment({
        github,
        owner,
        repo,
        prNumber: pr.number,
        comments,
        sourceContext: explicitNonIssueSourceContext,
        core,
      });
    } catch (error) {
      core.warning(`Failed to resolve workflow source repair comment: ${error.message}`);
    }
    return;
  }

  if (!issueNumber) {
    if (sourceContext.isValid && !sourceContext.requiresIssue) {
      core.info(
        `PR #${pr.number} has valid non-issue workflow source context (${formatSourceContextForLog(sourceContext)}); skipping issue-sourced body sync.`,
      );
      try {
        const comments = await github.paginate(github.rest.issues.listComments, {
          owner,
          repo,
          issue_number: pr.number,
        });
        await resolveSourceContextRepairComment({
          github,
          owner,
          repo,
          prNumber: pr.number,
          comments,
          sourceContext,
          core,
        });
      } catch (error) {
        core.warning(`Failed to resolve workflow source repair comment: ${error.message}`);
      }
      return;
    }

    const marker = '<!-- missing-issue-warning -->';
    const warningMsg = `Unable to determine workflow source context for PR #${pr.number}. Add a GitHub issue reference or another valid Workflow Source entry.`;
    core.warning(warningMsg);

    try {
      const comments = await github.paginate(github.rest.issues.listComments, {
        owner,
        repo,
        issue_number: pr.number,
      });
      // Find existing warning comment by marker to enable upsert pattern
      const existingWarning = comments.find((c) => c.body && c.body.includes(marker));
      const commentBody = buildSourceContextRepairCommentBody(pr.number);
      
      if (existingWarning) {
        if (existingWarning.body !== commentBody) {
          await updateIssueCommentWithRetry({
            github,
            owner,
            repo,
            commentId: existingWarning.id,
            body: commentBody,
            core,
          });
          core.info(`Updated workflow source repair comment (id: ${existingWarning.id})`);
        } else {
          core.info(`Workflow source repair comment already exists (id: ${existingWarning.id})`);
        }
      } else {
        await createIssueCommentWithRetry({
          github,
          owner,
          repo,
          issueNumber: pr.number,
          body: commentBody,
          core,
        });
      }
    } catch (error) {
      core.warning(`Failed to post warning comment: ${error.message}`);
    }
    return;
  }

  core.info(`Fetching content from issue #${issueNumber} for PR #${pr.number}`);
  const issueResponse = await withRetries(
    () => github.rest.issues.get({owner, repo, issue_number: issueNumber}),
    {description: `issues.get #${issueNumber}`, core},
  );
  const issueBody = stripGeneratedBlocks(issueResponse.data.body || '');

  try {
    const comments = await github.paginate(github.rest.issues.listComments, {
      owner,
      repo,
      issue_number: pr.number,
    });
    await resolveSourceContextRepairComment({
      github,
      owner,
      repo,
      prNumber: pr.number,
      comments,
      sourceContext,
      core,
    });
  } catch (error) {
    core.warning(`Failed to resolve workflow source repair comment: ${error.message}`);
  }

  if (!issueBody) {
    core.warning(`Issue #${issueNumber} has no body content`);
  } else {
    core.debug(`Issue body length: ${issueBody.length} characters`);
  }

  function extractWithAliases(body, aliases) {
    for (const alias of aliases) {
      const content = extractSection(body, alias);
      if (content) return content;
    }
    return '';
  }

  function buildRichSummary(body) {
    core.info('Building rich summary from issue sections...');
    const why = normalizeWhitespace(extractSection(body, 'Why'));
    const scopeRaw = normalizeWhitespace(extractSection(body, 'Scope'));
    const nonGoals = normalizeWhitespace(extractSection(body, 'Non-Goals'));
    const goal = normalizeWhitespace(extractSection(body, 'Goal'));

    const parts = [];
    if (why) parts.push(why);
    if (goal) parts.push(goal);
    if (scopeRaw) parts.push(`\n**Scope:** ${scopeRaw}`);
    if (nonGoals) parts.push(`**Non-Goals:** ${nonGoals}`);

    return parts.join('\n\n');
  }

  const summaryRich = buildRichSummary(issueBody);
  const summary = summaryRich || normalizeWhitespace(extractWithAliases(issueBody, ['Summary', 'Description', 'Overview']));
  const testing = normalizeWhitespace(extractWithAliases(issueBody, ['Testing', 'Test Plan', 'Validation']));
  const ci = normalizeWhitespace(extractWithAliases(issueBody, ['CI readiness', 'Implementation notes', 'Technical notes']));

  const parsedSections = parseScopeTasksAcceptanceSections(issueBody);
  const scope = parsedSections.scope || extractSection(issueBody, 'Scope') || '';
  const tasks = parsedSections.tasks || extractSection(issueBody, 'Tasks') || '';
  const acceptance =
    parsedSections.acceptance
    || extractWithAliases(issueBody, ['Acceptance criteria', 'Success criteria', 'Definition of done'])
    || '';
  let contextSection = extractSection(issueBody, 'Context for Agent')
    || extractBlock(pr.body || '', 'context')
    || '';
  contextSection = augmentContextWithRelatedIssues(contextSection, issueBody);

  const runnerWorkflowClosureAllowed = fetchRunnerWorkflowPreambleClosureAllowed(
    issueNumber,
    owner,
    repo,
    core,
  );
  const preamble = buildPreamble({
    summary,
    testing,
    ci,
    issueNumber,
    owner,
    repo,
    sourceIssue: issueResponse.data,
    via: extractIssueSourceFromPull(pr).via,
    runnerWorkflowClosureAllowed,
  });

  const workflowRuns = await collectStatusWorkflowRuns({
    github, owner, repo, headSha: pr.head.sha, core,
  });

  const requiredChecksRaw = await fetchRequiredChecks(github, owner, repo, pr.base.ref, core);
  // Avoid mutating the returned array - create a new one with 'gate' appended if needed
  const requiredChecks = (!requiredChecksRaw.includes('gate') && pr.base.ref)
    ? [...requiredChecksRaw, 'gate']
    : requiredChecksRaw;

  const issueComments = await fetchIssueComments(github, owner, repo, pr.number, core);
  // Fetch checkbox states from connector bot comments to merge into status summary
  const connectorStates = parseConnectorCheckboxStatesFromComments(issueComments, core);
  const unauthorizedAuthors = findUnauthorizedCompletionAuthors(issueComments);
  try {
    await upsertCompletionAuthorWarning({
      github,
      owner,
      repo,
      prNumber: pr.number,
      comments: issueComments,
      unauthorizedLogins: unauthorizedAuthors,
      core,
    });
  } catch (error) {
    core.warning(`Completion author warning skipped: ${error.message}`);
  }

  const agentType = resolveAgentType({ inputs, env: process.env, pr });

  const statusBlock = buildStatusBlock({
    scope,
    contextSection,
    tasks,
    acceptance,
    headSha: prInfo.headSha,
    workflowRuns,
    requiredChecks,
    existingBody: pr.body,
    connectorStates,
    core,
    agentType,
    owner,
    repo,
  });

  // Strip PR template content that GitHub may have prepended when the PR was created
  // This only affects agent PRs (those linked to issues with agent processing)
  const cleanedBody = stripPrTemplateContent(pr.body || '');
  
  const bodyWithPreamble = upsertBlock(cleanedBody, 'pr-preamble', preamble);
  let newBody = upsertBlock(bodyWithPreamble, 'auto-status-summary', statusBlock);
  // A status refresh replaces the block that Keepalive uses for its gate report.
  // Rebuild it from trusted results for the live head and acceptance criteria.
  const gateState = issueComments.filter(isTrustedKeepaliveStateComment)
    .map(comment => parseStateComment(comment.body)?.data)
    .findLast(state => state?.pr_number === pr.number
      && state.deterministic_gates?.head_sha === pr.head.sha);
  if (gateState?.deterministic_gates?.results?.length) {
    try {
      const { acceptanceGatePlan, renderDeterministicGates } = require('./keepalive_loop');
      const gates = await acceptanceGatePlan({ github, context, pr, state: gateState, markdown: issueBody });
      if (gates.results.length) {
        const { data: livePr } = await github.rest.pulls.get({ owner, repo, pull_number: pr.number });
        if (livePr.state !== 'open' || livePr.head.sha !== pr.head.sha || livePr.body !== pr.body) {
          core.info(`Skipping gate report refresh for PR #${pr.number} because the PR changed.`);
          return;
        }
        newBody = renderDeterministicGates(newBody, gates);
      }
    } catch (error) {
      core.warning(`Unable to revalidate the Keepalive gate report for PR #${pr.number}: ${error.message}`);
    }
  }

  // GitHub reads the whole body, so a held issue must not be closed from any part of
  // it. Once the evidence is complete, the preamble supplies the closing keyword.
  if (runnerWorkflowClosureAllowed === false) {
    newBody = neutralizeClosingDirectives(newBody, { issueNumber, owner, repo });
  }

  if (newBody !== (pr.body || '')) {
    await withRetries(
      () => github.rest.pulls.update({
        owner,
        repo,
        pull_number: pr.number,
        body: newBody,
      }),
      {description: `pulls.update #${pr.number}`, delayMs: 1500, core},
    );
    core.info(`Updated PR #${pr.number} body with synchronized sections from issue #${issueNumber}.`);
    return;
  }

    core.info('PR body already up to date; no changes required.');
  } catch (error) {
    if (isRateLimitError(error)) {
      const message = error instanceof Error ? error.message : String(error);
      core.warning(`PR Meta update skipped due to GitHub API rate limiting: ${message}`);
      return;
    }
    const message = error instanceof Error ? error.message : String(error);
    core.setFailed(`PR Meta update failed: ${message}`);
  }
}

module.exports = {
  stripGeneratedBlocks,
  run,
  // Export utilities for testing
  normalizeWhitespace,
  extractSection,
  ensureChecklist,
  coalesceWrappedChecklist,
  extractBlock,
  extractContextSectionWithPython,
  extractIssueRefsFromText,
  augmentContextWithRelatedIssues,
  parseCheckboxStates,
  mergeCheckboxStates,
  fetchConnectorCheckboxStates,
  fetchIssueComments,
  parseConnectorCheckboxStatesFromComments,
  findUnauthorizedCompletionAuthors,
  buildCompletionAuthorWarningBody,
  upsertCompletionAuthorWarning,
  stripPrTemplateContent,
  upsertBlock,
  filterWorkflowRunsForStatus,
  collectStatusWorkflowRuns,
  buildContextBlock,
  buildPreamble,
  neutralizeClosingDirectives,
  fetchRunnerWorkflowPreambleClosureAllowed,
  isRunnerWorkflowTrackingIssue,
  RUNNER_WORKFLOW_TRACKING_ISSUE,
  RUNNER_WORKFLOW_TRACKING_REPO,
  buildSourceContextRepairCommentBody,
  buildSourceContextResolvedCommentBody,
  prLabelNames,
  isReleasePleasePr,
  resolveExplicitNonIssueWorkflowSourceContext,
  extractExplicitIssueSyncNumbers,
  hasExplicitIssueSyncReference,
  resolveNonIssueWorkflowSourceContextForBodySync,
  resolveSourceContextRepairComment,
  isCampaignIssue,
  isGoalDriftIssue,
  buildStatusBlock,
  withRetries,
  RateLimitError,
  isRateLimitError,
  resolveAgentType,
  discoverPr,
};
