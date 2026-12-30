'use strict';

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { rateLimitExpired } = require('./rate_limit_receipt');
const { execFile } = require('child_process');
const { extractIssueNumberFromPull } = require('./source_context');

const REPO_ROOT = path.resolve(__dirname, '../..');

const _NESTED_GATE_ENV_KEYS_TO_DROP = [
  'PYTEST_XDIST_WORKER',
  'PYTEST_XDIST_WORKER_COUNT',
  'PYTEST_XDIST_TESTRUNUID',
];

function acceptanceSubprocessEnv() {
  const env = { ...process.env, PYTHONPATH: REPO_ROOT, PYTEST_ADDOPTS: '' };
  for (const key of _NESTED_GATE_ENV_KEYS_TO_DROP) {
    delete env[key];
  }
  return env;
}

// Use the same extractor for the stop decision and the pre-agent runner. A
// missing interpreter/extractor is an error, never evidence of zero gates.
async function extractAcceptanceCommands(markdown) {
  const stdout = await new Promise((resolve, reject) => {
    const child = execFile(process.env.PYTHON || 'python3', [
      path.resolve(__dirname, '../../scripts/runner_lib/acceptance_gate.py'), '--extract',
    ], { encoding: 'utf8', timeout: 30000, env: acceptanceSubprocessEnv() }, (error, output, stderr) => {
      if (error) {
        reject(new Error(`Acceptance gate extraction failed: ${error.message || stderr}`));
      } else {
        resolve(output);
      }
    });
    child.stdin.on('error', (error) => {
      reject(new Error(`Acceptance gate extraction failed: ${error.message}`));
    });
    child.stdin.end(markdown);
  });
  return JSON.parse(stdout);
}

// Different authored gates can normalize to the same command in one criterion.
// Older saved results omit original_command; explicit null identifies an unnormalized gate.
function findGateResult(results, command) {
  return results.find(result =>
    result.command === command.command && result.criterion === command.criterion
    && (result.original_command === undefined
      || result.original_command === (command.original_command ?? null)));
}

const CANONICAL_ACCEPTANCE_SCRIPT = path.resolve(
  REPO_ROOT,
  'scripts/runner_lib/keepalive_canonical_acceptance.py',
);

async function persistCanonicalAcceptanceBodiesIfNeeded({ github, context, core, pr }) {
  const issueNumber = extractIssueNumberFromPull(pr);
  if (!issueNumber || !pr?.body) {
    return pr;
  }
  let patchedBody;
  try {
    patchedBody = await new Promise((resolve, reject) => {
      const child = execFile(process.env.PYTHON || 'python3', [
        CANONICAL_ACCEPTANCE_SCRIPT,
        '--patch-pr',
        String(issueNumber),
      ], {
        encoding: 'utf8',
        timeout: 120000,
        env: acceptanceSubprocessEnv(),
      }, (error, output, stderr) => {
        if (error) {
          reject(new Error(
            `Canonical acceptance patch failed: ${error.message || stderr}`,
          ));
        } else {
          resolve(output);
        }
      });
      child.stdin.on('error', (error) => {
        reject(new Error(`Canonical acceptance patch failed: ${error.message}`));
      });
      child.stdin.end(pr.body);
    });
  } catch (error) {
    core?.warning?.(`Skipping canonical acceptance persist for PR #${pr.number}: ${error.message}`);
    return pr;
  }
  const originalBody = pr.body || '';
  if (!patchedBody || patchedBody.trimEnd() === originalBody.trimEnd()) {
    return pr;
  }
  if (!github?.rest?.pulls?.update || !context?.repo) {
    return { ...pr, body: patchedBody };
  }
  await github.rest.pulls.update({
    ...context.repo,
    pull_number: pr.number,
    body: patchedBody,
  });
  core?.info?.(
    `Persisted canonical pytest acceptance gates on PR #${pr.number} (issue #${issueNumber})`,
  );
  return { ...pr, body: patchedBody };
}

const ACCEPTANCE_GATE_SCRIPT = path.resolve(__dirname, '../../scripts/runner_lib/acceptance_gate.py');

async function resolveAcceptanceMarkdown(markdown, issueNumber) {
  if (!issueNumber) return markdown;
  const body = markdown || '';
  const stdout = await new Promise((resolve, reject) => {
    const child = execFile(process.env.PYTHON || 'python3', [
      ACCEPTANCE_GATE_SCRIPT, '--resolve-markdown', '--issue', String(issueNumber),
    ], { encoding: 'utf8', timeout: 30000, env: acceptanceSubprocessEnv() }, (error, output, stderr) => {
      if (error) {
        reject(new Error(`Acceptance markdown resolution failed: ${error.message || stderr}`));
      } else {
        resolve(output);
      }
    });
    child.stdin.on('error', (error) => {
      reject(new Error(`Acceptance markdown resolution failed: ${error.message}`));
    });
    child.stdin.end(body);
  });
  if (!stdout || stdout.trimEnd() === body.trimEnd()) {
    return markdown;
  }
  return stdout.trimEnd();
}

async function acceptanceGatePlan({ github, context, pr, state, markdown: issueSnapshot }) {
  const issueNumber = extractIssueNumberFromPull(pr);
  // Deliberately bypass the API cache: edits must affect this verify round.
  let linkedIssueFetchFailed = false;
  let markdown = issueSnapshot;
  if (markdown == null) {
    if (issueNumber) {
      try {
        markdown = (await github.rest.issues.get({ ...context.repo, issue_number: issueNumber })).data.body || '';
      } catch (error) {
        linkedIssueFetchFailed = true;
        markdown = '';
      }
    } else {
      markdown = pr.body || '';
    }
  }
  markdown = await resolveAcceptanceMarkdown(markdown, issueNumber);
  let commands = await extractAcceptanceCommands(markdown);
  // Acceptance often lives only on the PR; fall back before reporting 0/0 gates.
  if (commands.length === 0 && pr.body) {
    const prAcceptance = parseScopeTasksAcceptanceSections(pr.body).acceptance;
    if (prAcceptance?.trim()) {
      const resolvedPr = await resolveAcceptanceMarkdown(
        `### Acceptance Criteria\n${prAcceptance.trim()}`,
        issueNumber,
      );
      const prCommands = await extractAcceptanceCommands(resolvedPr);
      if (prCommands.length > 0) {
        markdown = resolvedPr;
        commands = prCommands;
      }
    }
  }
  // Issue #6719: legacy Gate prose may not be present on the linked issue or PR body when
  // tasks are done; still load the recorded-comparison and deliberate-break pytest gates.
  if (commands.length === 0 && Number(issueNumber) === 6719) {
    const legacyStub = '### Acceptance Criteria\n- [ ] Run the `Python 3.14 Gate` test suite';
    const resolvedStub = await resolveAcceptanceMarkdown(legacyStub, issueNumber);
    const stubCommands = await extractAcceptanceCommands(resolvedStub);
    if (stubCommands.length > 0) {
      markdown = resolvedStub;
      commands = stubCommands;
    }
  }
  if (linkedIssueFetchFailed && commands.length === 0) {
    throw new Error('Linked issue unavailable');
  }
  const authored = markdown.replace(/(?:\n)?^Deterministic gates: \d+\/\d+ passed[^\S\n]*\n?(?:Criterion \d+:.*\n?)*/gm, '');
  const sections = parseScopeTasksAcceptanceSections(authored);
  const sourceHash = crypto.createHash('sha256').update(JSON.stringify({
    tasks: (sections.tasks || '').trim(), acceptance: (sections.acceptance || '').trim(), commands,
  })).digest('hex');
  const previous = state?.deterministic_gates;
  const current = previous?.head_sha === pr.head.sha && previous?.source_hash === sourceHash;
  const results = current && Array.isArray(previous.results) ? previous.results : [];
  const passed = commands.filter(command => findGateResult(results, command)?.exit_code === 0).length;
  return {
    markdown, commands, head_sha: pr.head.sha, source_hash: sourceHash,
    results, passed, total: commands.length, complete: passed === commands.length,
  };
}

function deterministicGatePrompt(gates) {
  if (!gates) return '';
  const failures = gates.commands.filter(command => findGateResult(gates.results, command)?.exit_code !== 0);
  const details = failures.map(command => {
    const result = findGateResult(gates.results, command);
    return `${command.command} (exit ${result?.exit_code ?? 'not run on this head/criteria'})\n${result?.output || ''}`;
  });
  return [
    `Deterministic gates: ${gates.passed}/${gates.total} passed`, ...details,
    'Current source acceptance criteria (only passing deterministic gates may be checked):',
    parseScopeTasksAcceptanceSections(gates.markdown).acceptance || '',
  ].join('\n\n');
}

// A gate belongs to the acceptance checkbox with its own criterion number (the k-th checkbox is
// criterion k, the numbering acceptance_gate.py extracts), and the checkbox must name the gate's
// authored or normalized command as a whole token (inside backticks, or bounded by whitespace /
// line ends). Text alone attached a pinned gate to a bare criterion with the same normalized
// command, so a failing pinned gate unchecked a passing criterion
// (stranske/learning-management-system#829 review, Workflows#4686).
function textNamesCommand(text, command) {
  if (!command) return false;
  const escaped = command.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`(?:^|[\\s\`])${escaped}(?=$|[\\s\`])`, 'm').test(text);
}

function criterionNamesGate(criterion, criterionIndex, command) {
  return command.criterion === criterionIndex
    && (textNamesCommand(criterion, command.original_command) || textNamesCommand(criterion, command.command));
}

function renderDeterministicGates(body, gates) {
  const passed = gates.commands.filter(command => findGateResult(gates.results, command)?.exit_code === 0).length;
  const line = `Deterministic gates: ${passed}/${gates.commands.length} passed`;
  const details = gates.commands.map(command => {
    const result = findGateResult(gates.results, command);
    return `Criterion ${command.criterion + 1}: ${result?.exit_code === 0 ? 'PASS' : 'FAIL'} — \`${command.command}\` (exit ${result?.exit_code ?? 'missing'})`;
  });
  const report = [line, ...details].join('\n');
  body = body.replace(/(?:\n)?^Deterministic gates: \d+\/\d+ passed[^\S\n]*\n?(?:Criterion \d+:.*\n?)*/gm, '').trimEnd();
  // Only a passing result can leave a named acceptance checkbox checked.
  // Preserve manual-only criteria and never auto-check them from test output.
  let inAcceptance = false;
  let acceptanceLevel = 0;
  let checkboxIndex = -1;
  let fence = null;
  const stepFence = (line, openFence) => {
    const delimiter = line.match(/^\s*(`{3,}|~{3,})(.*)$/);
    if (!delimiter) return openFence;
    const token = delimiter[1];
    const info = delimiter[2];
    if (!openFence) {
      if (token[0] === '`' && info.includes('`')) return openFence;
      return token;
    }
    if (token[0] === openFence[0] && token.length >= openFence.length && !info.trim()) return null;
    return openFence;
  };
  const lines = body.split('\n');
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    const inFence = fence !== null;
    fence = stepFence(line, fence);
    if (inFence) continue;
    const heading = line.match(/^(#{1,6})\s+(.+)/);
    if (heading) {
      if (/^Acceptance criteria\s*$/i.test(heading[2])) {
        inAcceptance = true;
        acceptanceLevel = heading[1].length;
        checkboxIndex = -1;
      } else if (heading[1].length <= acceptanceLevel) inAcceptance = false;
    }
    if (!inAcceptance || !/^\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\]/.test(line)) continue;
    checkboxIndex++;
    if (!/^\s*(?:[-*+]|\d+[.)])\s+\[[xX]\]/.test(line)) continue;
    let end = index + 1;
    let scanFence = fence;
    while (end < lines.length) {
      const boundaryLine = lines[end];
      const boundaryInsideFence = scanFence !== null;
      scanFence = stepFence(boundaryLine, scanFence);
      if (!boundaryInsideFence && (/^\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\]/.test(boundaryLine) || /^#{1,6}\s/.test(boundaryLine))) break;
      end++;
    }
    const criterion = lines.slice(index, end).join('\n');
    const matched = gates.commands.filter(command => criterionNamesGate(criterion, checkboxIndex, command));
    if (matched.some(command => findGateResult(gates.results, command)?.exit_code !== 0)) {
      lines[index] = lines[index].replace(/\[[xX]\]/, '[ ]');
    }
  }
  body = lines.join('\n');
  const end = '<!-- auto-status-summary:end -->';
  if (body.includes(end)) return body.replace(end, `${report}\n\n${end}`);
  return `${body}\n\n${report}\n`;
}

const {
  parseScopeTasksAcceptanceSections,
  visibleChecklistContent,
  stripPrTemplateControls,
  stripAutoGeneratedReleaseNotes,
} = require('./issue_scope_parser');
const { getGithubApiCache } = require('./github-api-cache-client');
const {
  isKeepaliveStateReadError,
  loadKeepaliveState,
  formatStateComment: encodeStateComment,
  upsertStateCommentBody,
} = require('./keepalive_state');

function formatStateComment(state) {
  // Captured test output can contain HTML comment delimiters. Escape embedded
  // closers in the JSON so they cannot truncate the persisted state comment.
  const encoded = encodeStateComment(state);
  const end = encoded.lastIndexOf(' -->');
  return encoded.slice(0, end).replace(/-->/g, '--\\u003e') + encoded.slice(end);
}
const { resolvePromptMode } = require('./keepalive_prompt_routing');
const { classifyError, ERROR_CATEGORIES } = require('./error_classifier');
const { formatFailureComment } = require('./failure_comment_formatter');
const { detectConflicts } = require('./conflict_detector');
const { parseTimeoutConfig } = require('./timeout_config');
const { ensureRateLimitWrapped } = require('./github-rate-limited-wrapper');
const { verifyAuthorityChallengeClaim } = require('./keepalive_challenge_due');
const {
  beginChallenge,
  confirmChallenge,
  reopenUnconfirmedChallenge,
  authorityAttemptOwnsRecoveryReceipt,
  requester,
} = require('./keepalive_authority_state');

// Token load balancer for rate limit management
let tokenLoadBalancer = null;
try {
  tokenLoadBalancer = require('./token_load_balancer');
} catch (error) {
  // Load balancer not available - will use fallback
}

const KEEPALIVE_TASK = 'keepalive-loop';
const ATTEMPT_HISTORY_LIMIT = 20;
const ATTEMPTED_TASK_LIMIT = 20;
const AUTOMATION_ATTENTION_LABELS = ['agent:needs-attention'];

/** Legacy progress-review rounds stored `review`; treat them as ordinary agent rounds. */
function normalizePersistedKeepaliveState(state) {
  if (!state || typeof state !== 'object') {
    return state;
  }
  if (normalise(state.last_action).toLowerCase() === 'review') {
    return { ...state, last_action: 'run' };
  }
  return state;
}

/** Classify captured provider output, independently of GitHub API quota deferral. */
function classifyCompletion(output, exitCode, producedWork = false, pushOutcome = '') {
  // GitHub refused a .github/workflows/ file from the App (push_agent_changes.py). Record that
  // instead of no_progress/progressed even when the other changes were pushed (#6138).
  const outcome = String(pushOutcome || '').trim();
  if (outcome === 'workflow_merge_push_refused') return 'workflow_merge_push_refused';
  if (outcome === 'workflow_file_refused') return 'workflow_file_refused';
  if (producedWork === true) return 'progressed';
  const text = String(output || '');
  // Retry timing alone also occurs on connection and service failures; require
  // an explicit quota or HTTP 429 signal before rotating away from a provider.
  // Muse words it "API error 429 ...: Subscription quota exhausted ... (rate_limit_error)"; until
  // 2026-12-10 none of these matched it, so a spent weekly window read as "failed" and was retried.
  if (Number(exitCode) === 429 ||
      /\b(?:HTTP(?:\/\d(?:\.\d)?)?\s*[:=]?\s*429|API\s+error\s+429|you['’]ve\s+hit\s+your\s+(?:usage\s+limits?|(?:session|weekly)\s+limit)|individual\s+quota\s+reached|rate[ -]?limit(?:s|ed)?\s+exceeded|usage\s+limits?\s+exceeded|quota\s+(?:exceeded|exhausted)|insufficient_quota|rate_limit_error)\b/i.test(text)) {
    return 'rate_limited';
  }
  if (exitCode !== undefined && exitCode !== null && exitCode !== '' && Number(exitCode) !== 0) {
    return 'failed';
  }
  // The writer reconciles this success with measured branch/checklist progress.
  return text.trim() ? 'progressed' : 'no_progress';
}

/**
 * A receipt measured productive work. A workflow-file refusal keeps its own reason, so its measured
 * productivity (the branch head moved or checklist progress was observed) is read from `productive`.
 */
function completionProducedWork(record) {
  const reason = record?.completion?.reason;
  return reason === 'progressed' ||
    (reason === 'workflow_file_refused' && record?.productive === true);
}

const REFUSAL_PATH_CHAR = /[\p{L}\p{N}_\-/]/u;
const REFUSAL_NAME_CHAR = /[\p{L}\p{N}_]/u;

function codePointBefore(text, index) {
  if (index <= 0) return '';
  const low = text.charCodeAt(index - 1);
  if (index >= 2 && low >= 0xdc00 && low <= 0xdfff) {
    const high = text.charCodeAt(index - 2);
    if (high >= 0xd800 && high <= 0xdbff) return text.slice(index - 2, index);
  }
  return text[index - 1];
}

function codePointFrom(text, index) {
  return index < text.length ? String.fromCodePoint(text.codePointAt(index)) : '';
}

/**
 * Blank out each literal occurrence of a refused path that is not part of a longer path. The path
 * is matched with indexOf, never compiled into a RegExp, so a file name cannot shape a pattern.
 */
function removeRefusedPath(text, path) {
  let out = '';
  let from = 0;
  let found = false;
  for (let at = text.indexOf(path); at !== -1; at = text.indexOf(path, at + 1)) {
    if (at < from) continue;
    const before = codePointBefore(text, at);
    const end = at + path.length;
    const after = codePointFrom(text, end);
    if (before && (before === '.' || REFUSAL_PATH_CHAR.test(before))) continue;
    if (after && (REFUSAL_PATH_CHAR.test(after) ||
      (after === '.' && REFUSAL_NAME_CHAR.test(codePointFrom(text, end + 1))))) continue;
    out += `${text.slice(from, at)} `;
    from = end;
    found = true;
  }
  return { text: out + text.slice(from), found };
}

/**
 * File references left in free text: a qualified path (a directory separator and a file extension)
 * or a repository-root file such as `README.md`.
 */
function filePathsIn(text) {
  return (String(text).match(/[\p{L}\p{N}_\-./]+/gu) || [])
    .map(token => token.replace(/\.+$/, ''))
    .filter(token => !token.startsWith('/') && (token.includes('/')
      ? /\/[^/]*\.[\p{L}\p{N}_]+$/u.test(token)
      : /^[\p{L}\p{N}_\-.]{2,}\.\p{L}[\p{L}\p{N}_]*$/u.test(token)));
}

/**
 * True when one open task needs only the refused files: it names at least one exactly (qualified
 * path, or a basename that identifies a single refused file) and names no other file.
 */
function taskNeedsOnlyRefusedFiles(task, refused) {
  let rest = ` ${task} `.replace(/(^|[^\p{L}\p{N}_\-/.])\.\//gu, '$1');
  let named = false;
  const take = path => {
    const result = removeRefusedPath(rest, path);
    rest = result.text;
    named = named || result.found;
  };
  [...refused].sort((a, b) => b.length - a.length).forEach(take);
  const basenames = new Map();
  for (const path of refused) {
    const name = path.split('/').pop();
    basenames.set(name, (basenames.get(name) || 0) + 1);
  }
  for (const [name, count] of basenames) {
    if (count === 1 && name) take(name);
  }
  return named && filePathsIn(rest).length === 0;
}

/**
 * True when the latest completion was a workflow-file refusal bound to the PR's current head and
 * every unchecked task needs only the refused files. Another hosted round could only write the same
 * refused change again, so it waits for a local agent or a new head (#6138). The refusal is bound to
 * the verified delivery SHA (or the rejected target head of a refusal-only round), not to the later
 * head observed for productivity.
 */
function workflowRefusalBlocksHead(completion, headSha, tasksText) {
  if (completion?.completion?.reason !== 'workflow_file_refused') return false;
  const head = String(headSha || '').trim();
  const boundHead = String(completion.completion.refused_head_sha || '').trim();
  if (!head || !boundHead || head !== boundHead) return false;
  const refused = [...new Set((completion.completion.refused_files || [])
    .map(path => String(path).trim()).filter(Boolean))];
  if (refused.length === 0) return false;
  const lines = String(tasksText || '').split(/\r?\n/);
  const open = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const match = /^\s*(?:[-*+]|\d+[.)])\s+\[\s\]\s+(.*)/.exec(line);
    if (match) {
      // Start a new task with this line's text
      let taskText = match[1];
      // Fold continuation lines: indented lines following this checkbox line
      let j = i + 1;
      while (j < lines.length && /^\s{2,}/.test(lines[j])) {
        taskText += ' ' + lines[j].trim();
        j++;
      }
      open.push(taskText);
    }
  }
  return open.length > 0 && open.every(task => taskNeedsOnlyRefusedFiles(task, refused));
}

/**
 * True when the latest completion refused to flatten an unpushed merge and is bound to this head.
 * Another hosted conflict round would repeat the same doomed push (#6414).
 */
function mergePushRefusedBlocksHead(completion, headSha) {
  if (completion?.completion?.reason !== 'workflow_merge_push_refused') return false;
  const head = String(headSha || '').trim();
  const bound = String(completion.completion.refused_head_sha || completion.head_sha || '').trim();
  return Boolean(head && bound && head === bound);
}

const WORKFLOW_CONFLICT_PREFIX = '.github/workflows/';

/** True when `main` changed a workflow file since the PR merge base. */
async function mainChangedWorkflowFilesSinceMergeBase(github, context, pr) {
  if (!github?.rest?.repos?.compareCommits || !pr?.head?.sha) return false;
  let defaultBranch = pr.base?.repo?.default_branch || context.payload?.repository?.default_branch;
  if (!defaultBranch) {
    try {
      const { data: repo } = await github.rest.repos.get({
        owner: context.repo.owner,
        repo: context.repo.repo,
      });
      defaultBranch = repo.default_branch;
    } catch {
      return false;
    }
  }
  try {
    const { data: span } = await github.rest.repos.compareCommits({
      owner: context.repo.owner,
      repo: context.repo.repo,
      base: pr.head.sha,
      head: defaultBranch,
    });
    const mergeBase = span.merge_base_commit?.sha;
    if (!mergeBase) return false;
    const { data: onMain } = await github.rest.repos.compareCommits({
      owner: context.repo.owner,
      repo: context.repo.repo,
      base: mergeBase,
      head: defaultBranch,
    });
    return (onMain.files || []).some((file) => String(file.filename || '')
      .startsWith(WORKFLOW_CONFLICT_PREFIX));
  } catch {
    return false;
  }
}

/** Read the latest terminal record bound to its authoritative runner reservation. */
async function loadLatestCompletion({ github, context, prNumber }) {
  if (!github.paginate || !github.rest?.issues?.listComments) return null;
  const comments = await github.paginate(github.rest.issues.listComments, {
    ...context.repo, issue_number: prNumber, per_page: 100,
  });
  const trustedAuthors = new Set([
    'chatgpt-codex-connector', 'chatgpt-codex-connector[bot]', 'github-actions[bot]',
    'stranske', 'stranske-automation-bot',
  ]);
  const reservations = new Map();
  const receipts = new Map();
  const legacy = new Map();
  for (const comment of [...comments].sort((a, b) => Number(b.id) - Number(a.id))) {
    const author = String(comment.user?.login || '').toLowerCase();
    if (!trustedAuthors.has(author) &&
        !['OWNER', 'MEMBER', 'COLLABORATOR'].includes(comment.author_association)) continue;
    const marker = /<!--\s*runner-(reservation|completion|dispatch):([a-z0-9_-]+):(\d+):v1\s+(.*?)\s*-->/s
      .exec(comment.body || '');
    if (!marker || Number(marker[3]) !== prNumber) continue;
    const [, kind, provider, , encoded] = marker;
    const newestReservation = kind === 'reservation' && !reservations.has(provider);
    // A corrupt newest reservation still supersedes older evidence, just as in
    // runner_lib. Never fall back to an older completed attempt in that case.
    if (newestReservation) reservations.set(provider, {});
    let payload;
    try {
      payload = JSON.parse(encoded.startsWith('base64:')
        ? Buffer.from(encoded.slice(7), 'base64').toString('utf8') : encoded);
    } catch { continue; }
    if (payload?.provider !== provider) continue;
    if (kind === 'reservation') {
      if (newestReservation) reservations.set(provider, payload);
    } else if (kind === 'dispatch') {
      if (!legacy.has(provider)) legacy.set(provider, payload);
    } else if (payload.schema === 'runner-completion-receipt/v1' &&
        payload.record?.reservation_id === payload.reservation_id &&
        payload.record?.provider === provider && payload.record?.pr_number === prNumber) {
      const key = `${provider}:${payload.reservation_id}`;
      if (!receipts.has(key)) receipts.set(key, payload.record);
    }
  }
  const records = [];
  let newestPendingAt = 0;
  for (const provider of new Set([...reservations.keys(), ...legacy.keys()])) {
    const reservation = reservations.get(provider) || legacy.get(provider);
    if (reservation.pr_number !== prNumber) continue;
    const record = receipts.get(`${provider}:${reservation.reservation_id}`) || reservation;
    if (record.status === 'pending') {
      newestPendingAt = Math.max(newestPendingAt, Date.parse(record.started_at) || 0);
    }
    if (['completed', 'error'].includes(record.status) && Number.isFinite(Date.parse(record.completed_at))) {
      records.push(record);
    }
  }
  const latest = records.sort((a, b) => Date.parse(b.completed_at) - Date.parse(a.completed_at))[0];
  // An in-flight newer reservation must not expose an older provider's success
  // as fresh cleanup evidence, or replay an old rate-limit decision.
  if (!latest || Date.parse(latest.completed_at) < newestPendingAt) return null;
  const progressedAt = Math.max(0, ...records.filter(completionProducedWork)
    .map(r => Date.parse(r.completed_at)));
  const { isAgentInstallFailure } = require('./agent_delegation_policy.js');
  return {
    ...latest,
    install_failure_receipts: records.filter(isAgentInstallFailure),
    successful_completion_receipts: records.filter(r => r.status === 'completed' &&
      (completionProducedWork(r) || r.result?.success === true)),
    rate_limit_receipts: records.filter(r =>
      r.completion?.reason === 'rate_limited' && Date.parse(r.completed_at) > progressedAt),
  };
}

const TIMEOUT_VARIABLE_NAMES = [
  'WORKFLOW_TIMEOUT_DEFAULT',
  'WORKFLOW_TIMEOUT_EXTENDED',
  'WORKFLOW_TIMEOUT_WARNING_RATIO',
  'WORKFLOW_TIMEOUT_WARNING_MINUTES',
];

// NOTE: Prompt files live under .github/codex/prompts/ — this directory name is
// an API contract (baked into consumer repos). The prompts are agent-agnostic.
const PROMPT_ROUTES = {
  fix_ci: {
    mode: 'fix_ci',
    file: '.github/codex/prompts/fix_ci_failures.md',
  },
  conflict: {
    mode: 'conflict',
    file: '.github/codex/prompts/fix_merge_conflicts.md',
  },
  verify: {
    mode: 'verify',
    file: '.github/codex/prompts/verifier_acceptance_check.md',
  },
  normal: {
    mode: 'normal',
    file: '.github/codex/prompts/keepalive_next_task.md',
  },
};

const AGENT_EXECUTION_ACTIONS = new Set(['run', 'fix', 'conflict']);
const ZERO_ACTIVITY_ROUND_THRESHOLD = 2;
const DISPATCH_REFUSAL_ROUND_THRESHOLD = 2;
const DISPATCH_REFUSAL_CLEAR_MS = 24 * 60 * 60 * 1000;

// Resolve default agent from registry
let _defaultAgent = 'codex';
let _agentRegistry = { default_agent: 'codex', agents: {}, authority_shared_secrets: [] };
try {
  const { loadAgentRegistry } = require('./agent_registry.js');
  _agentRegistry = loadAgentRegistry();
  _defaultAgent = _agentRegistry.default_agent || 'codex';
} catch (_) { /* registry not available */ }

function normalise(value) {
  return String(value ?? '').trim();
}

function expectedTrustedSummaryAuthorType(author) {
  return normalise(author).toLowerCase().endsWith('[bot]') ? 'bot' : 'user';
}

function buildAuthorityChallengeEvidence({
  agentSummary,
  summaryReason,
  agentType,
  operation,
} = {}) {
  const rawSummary = normalise(agentSummary || summaryReason).replace(/\s+/g, ' ');
  const routedAgent = (normalise(agentType) || _defaultAgent).toLowerCase();
  const authorityCredentialAllowlist = new Set([
    ...(_agentRegistry.authority_shared_secrets || []),
    ...(_agentRegistry.agents?.[routedAgent]?.required_secrets || []),
  ].map(value => normalise(value)).filter(value => /^[A-Z][A-Z0-9]*_[A-Z0-9_]+$/.test(value)));
  const namedCredentialRemedyPatterns = [
    /\b(?:missing|required|unset|unavailable|undefined)\b\s+(?:the\s+)?(?:(?:api|oauth|access|auth|private|signing|service|bot)\s+)?(?:keys?|tokens?|secrets?|passwords?|credentials?)\s*[:=]?\s*\b([A-Z][A-Z0-9]*_[A-Z0-9_]+)\b/gi,
    /\b(?:missing|required|unset|unavailable|undefined)\b\s*[:=]?\s*\b([A-Z][A-Z0-9]*_[A-Z0-9_]+)\b/gi,
    /\bmissing\s+[A-Za-z][A-Za-z0-9_.-]*\s+auth\s*:\s*set\s+(?:the\s+)?([A-Z][A-Z0-9]*_[A-Z0-9_]+)\b/gi,
  ];
  let canonicalCredentialTarget = '';
  for (const pattern of namedCredentialRemedyPatterns) {
    for (const match of rawSummary.matchAll(pattern)) {
      if (authorityCredentialAllowlist.has(match[1])) canonicalCredentialTarget = match[1];
    }
  }
  const namespacedOauthScope = String.raw`(?:repo\s*:\s*(?:status|invite)|user\s*:\s*(?:email|follow)|codespace\s*:\s*secrets|(?:read|write|admin)\s*:\s*(?:org|repo_hook|public_key|gpg_key|ssh_signing_key|discussion|enterprise|project)|read\s*:\s*(?:user|audit_log|network_configurations)|write\s*:\s*network_configurations|admin\s*:\s*org_hook|manage_billing\s*:\s*(?:enterprise|copilot)|manage_runners\s*:\s*enterprise|scim\s*:\s*enterprise)`;
  const structuredPermissionTarget = String.raw`(?:(?:actions|attestations|checks|contents|deployments|discussions|id-token|issues|models|packages|pages|pull-requests|repository-projects|security-events|statuses|workflows?)\s*:\s*(?:read|write|admin|none)|${namespacedOauthScope})`;
  const standaloneOauthScope = String.raw`(?:repo|workflow|gist|notifications|user|delete_repo|codespace|copilot|project)`;
  const standaloneOauthScopes = new Set(
    ['repo', 'workflow', 'gist', 'notifications', 'user', 'delete_repo', 'codespace', 'copilot', 'project'],
  );
  const permissionTarget = String.raw`(?:${structuredPermissionTarget}|${standaloneOauthScope})`;
  // The target itself remains strictly allowlisted; presentation wrappers are
  // optional so plain, quoted, code, bold, and bracketed runner output all
  // produce the same bounded remedy.
  const quotedPermissionTarget = String.raw`(?:\*\*|__|[\x60"'\[<(])?(?<target>${permissionTarget})(?:\*\*|__|[\x60"'\])>])?`;
  const remedyCue = String.raw`(?:missing|required|requires?|needs?|insufficient|unavailable|unset|undefined|grant|enable)`;
  const permissionRemedyPatterns = [
    // A cue must be part of the same grammatical remedy as the target. Do not
    // let an unrelated target borrow a nearby cue or context word.
    new RegExp(String.raw`\b(?<cue>${remedyCue})\b\s+(?:the\s+)?(?<context>scopes?|permissions?)\b\s*(?:[:=]\s*)?${quotedPermissionTarget}`, 'gi'),
    new RegExp(String.raw`\b(?<cue>${remedyCue})\b\s+(?:the\s+)?${quotedPermissionTarget}\s+(?<context>scopes?|permissions?)\b`, 'gi'),
    new RegExp(String.raw`\b(?<context>scopes?|permissions?)\b\s*(?:is\s+|are\s+)?(?<cue>${remedyCue})\b\s*(?:[:=]\s*)?${quotedPermissionTarget}`, 'gi'),
    new RegExp(String.raw`\b(?<context>scopes?|permissions?)\b\s*(?:[:=]\s*)?${quotedPermissionTarget}\s+(?:is\s+|are\s+)?(?<cue>${remedyCue})\b`, 'gi'),
    new RegExp(String.raw`${quotedPermissionTarget}\s+(?<context>scopes?|permissions?)\b\s+(?:is\s+|are\s+)?(?<cue>${remedyCue})\b`, 'gi'),
  ];
  let contextualPermissionTarget = null;
  for (const pattern of permissionRemedyPatterns) {
    for (const match of rawSummary.matchAll(pattern)) {
      const { context, target } = match.groups;
      if (standaloneOauthScopes.has(target.toLowerCase()) && !context.toLowerCase().startsWith('scope')) continue;
      if (!contextualPermissionTarget || match.index > contextualPermissionTarget.index) {
        contextualPermissionTarget = { target, index: match.index };
      }
    }
  }
  const canonicalPermissionTarget = contextualPermissionTarget?.target
    ? contextualPermissionTarget.target.replace(/\s*:\s*/g, ':')
    : '';
  if (!rawSummary) {
    return { fingerprint: '', detail: '', humanAction: '', actionable: false };
  }
  // Durable state and human-visible actions never copy arbitrary runner text.
  // Extract only finite, explicitly allowlisted authority facts.
  const statusCodes = [...new Set(
    [...rawSummary.matchAll(/\b(?:HTTP\s*)?(401|403)\b/gi)].map(match => match[1]),
  )].sort();
  const challengedOperation = (normalise(operation) || 'run').toLowerCase();
  const actionable = Boolean(canonicalCredentialTarget || canonicalPermissionTarget);
  const detailParts = [];
  if (canonicalCredentialTarget) detailParts.push(`Required credential: ${canonicalCredentialTarget}`);
  if (canonicalPermissionTarget) detailParts.push(`Required permission: ${canonicalPermissionTarget}`);
  if (statusCodes.length) detailParts.push(`HTTP ${statusCodes.join('/')}`);
  const detail = detailParts.length
    ? detailParts.join('; ')
    : 'Authority failure';
  const fingerprintProjection = JSON.stringify({
    credential: canonicalCredentialTarget,
    permission: canonicalPermissionTarget.toLowerCase(),
    status_codes: statusCodes,
  });
  return {
    fingerprint: crypto.createHash('sha256')
      .update(`agent=${routedAgent}|operation=${challengedOperation}|${fingerprintProjection}`)
      .digest('hex'),
    detail,
    humanAction: actionable
      ? `Resolve the reproduced runner authority failure: ${detail}`
      : '',
    actionable,
  };
}

function selectEscalationDisposition({
  required,
  errorCategory,
  summaryReason,
  authorityChallengeConfirmed = false,
} = {}) {
  if (!required) return 'none';
  if (authorityChallengeConfirmed) return 'needs-human';
  const reason = normalise(summaryReason).toLowerCase();
  if (errorCategory === ERROR_CATEGORIES.auth && !reason.includes('rate-limit')) {
    return 'challenge-due';
  }
  // Runner/CI/resource/logic/unknown failures and exhausted iteration budgets
  // prove only that the current strategy stopped. They remain automation-owned.
  return 'automation-retry';
}

async function clearStaleHumanBlockerLabels({
  github,
  owner,
  repo,
  prNumber,
  core,
  automationOwned = false,
}) {
  if (!automationOwned) return { complete: true, removed: [] };
  let currentLabels = [];
  try {
    const { data } = await github.rest.issues.listLabelsOnIssue({
      owner,
      repo,
      issue_number: prNumber,
      per_page: 100,
    });
    currentLabels = (data || [])
      .map((label) => normalise(label?.name).toLowerCase())
      .filter(Boolean);
  } catch (error) {
    core?.warning?.(`Unable to inspect PR labels before stale human-blocker cleanup: ${error.message}`);
    return { complete: false, removed: [] };
  }

  // `needs-human` is a hard authority blocker. Keepalive never removes it:
  // label provenance can change between evaluation and this live read, so an
  // operator-confirmed blocker must be cleared only by the independent
  // challenge controller. This cleanup is limited to keepalive's own soft
  // attention label and requires persisted automation ownership.
  const staleLabels = AUTOMATION_ATTENTION_LABELS.filter((label) =>
    currentLabels.includes(label.toLowerCase())
  );
  const removed = [];
  let complete = true;
  for (const label of staleLabels) {
    try {
      await github.rest.issues.removeLabel({
        owner,
        repo,
        issue_number: prNumber,
        name: label,
      });
      removed.push(label);
    } catch (error) {
      if (error?.status === 404) {
        continue;
      }
      complete = false;
      core?.warning?.(`Failed to remove stale ${label} label: ${error.message}`);
    }
  }

  if (removed.length > 0) {
    core?.info?.(`Removed stale human-blocker label(s) after successful keepalive state: ${removed.join(', ')}`);
  }
  return { complete, removed };
}

function resolvePromptRouting({ scenario, mode, action, reason } = {}) {
  const resolvedMode = resolvePromptMode({ scenario, mode, action, reason });
  return PROMPT_ROUTES[resolvedMode] || PROMPT_ROUTES.normal;
}

function toBool(value, defaultValue = false) {
  const raw = normalise(value);
  if (!raw) return Boolean(defaultValue);
  if (['true', 'yes', '1', 'on', 'enabled'].includes(raw.toLowerCase())) {
    return true;
  }
  if (['false', 'no', '0', 'off', 'disabled'].includes(raw.toLowerCase())) {
    return false;
  }
  return Boolean(defaultValue);
}

function toNumber(value, fallback = 0) {
  if (value === null || value === undefined || value === '') {
    return Number.isFinite(fallback) ? Number(fallback) : 0;
  }
  const parsed = Number(value);
  if (Number.isFinite(parsed)) {
    return parsed;
  }
  const int = parseInt(String(value), 10);
  if (Number.isFinite(int)) {
    return int;
  }
  return Number.isFinite(fallback) ? Number(fallback) : 0;
}

function toPositiveInteger(value, fallback = 0) {
  const fallbackValue = Number.isSafeInteger(fallback) && fallback > 0 ? fallback : 0;

  if (typeof value === 'number') {
    return Number.isSafeInteger(value) && value > 0 ? value : fallbackValue;
  }

  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (/^[1-9]\d*$/.test(trimmed)) {
      const parsed = Number(trimmed);
      return Number.isSafeInteger(parsed) ? parsed : fallbackValue;
    }
  }

  return fallbackValue;
}

function toOptionalNumber(value) {
  if (value === null || value === undefined || value === '') {
    return null;
  }
  const parsed = Number(value);
  if (Number.isFinite(parsed)) {
    return parsed;
  }
  const int = parseInt(String(value), 10);
  if (Number.isFinite(int)) {
    return int;
  }
  return null;
}

function normaliseWarningRatio(value) {
  if (!Number.isFinite(value)) {
    return null;
  }
  if (value > 1 && value <= 100) {
    return value / 100;
  }
  return value;
}

function buildAttemptEntry({
  iteration,
  action,
  reason,
  runResult,
  promptMode,
  promptFile,
  gateConclusion,
  errorCategory,
  errorType,
  tasksTotal,
  tasksUnchecked,
  tasksCompletedDelta,
  allComplete,
}) {
  const actionValue = normalise(action) || 'unknown';
  const reasonValue = normalise(reason) || actionValue;
  const entry = {
    iteration: Math.max(0, toNumber(iteration, 0)),
    action: actionValue,
    reason: reasonValue,
  };

  if (runResult) {
    entry.run_result = normalise(runResult);
  }
  if (promptMode) {
    entry.prompt_mode = normalise(promptMode);
  }
  if (promptFile) {
    entry.prompt_file = normalise(promptFile);
  }
  if (gateConclusion) {
    entry.gate = normalise(gateConclusion);
  }
  if (errorCategory) {
    entry.error_category = normalise(errorCategory);
  }
  if (errorType) {
    entry.error_type = normalise(errorType);
  }
  if (Number.isFinite(tasksTotal)) {
    entry.tasks_total = Math.max(0, Math.floor(tasksTotal));
  }
  if (Number.isFinite(tasksUnchecked)) {
    entry.tasks_unchecked = Math.max(0, Math.floor(tasksUnchecked));
  }
  if (Number.isFinite(tasksCompletedDelta)) {
    entry.tasks_completed_delta = Math.max(0, Math.floor(tasksCompletedDelta));
  }
  if (typeof allComplete === 'boolean') {
    entry.all_complete = allComplete;
  }

  return entry;
}

function updateAttemptHistory(existing, nextEntry, limit = ATTEMPT_HISTORY_LIMIT) {
  const history = Array.isArray(existing)
    ? existing.filter((item) => item && typeof item === 'object')
    : [];
  if (!nextEntry || typeof nextEntry !== 'object') {
    return history.slice(-limit);
  }
  const trimmed = history.slice(-limit);
  const last = trimmed[trimmed.length - 1];
  if (
    last &&
    last.iteration === nextEntry.iteration &&
    last.action === nextEntry.action &&
    last.reason === nextEntry.reason
  ) {
    return [...trimmed.slice(0, -1), { ...last, ...nextEntry }];
  }
  return [...trimmed, nextEntry].slice(-limit);
}

function normaliseTaskText(value) {
  return String(value ?? '').replace(/\s+/g, ' ').trim();
}

function normaliseTaskKey(value) {
  return normaliseTaskText(value).toLowerCase();
}

function normaliseAttemptedTasks(value) {
  if (!Array.isArray(value)) {
    return [];
  }
  const entries = [];
  value.forEach((entry) => {
    if (typeof entry === 'string') {
      const task = normaliseTaskText(entry);
      if (task) {
        entries.push({ task, key: normaliseTaskKey(task) });
      }
      return;
    }
    if (entry && typeof entry === 'object') {
      const task = normaliseTaskText(entry.task || entry.text || '');
      if (!task) {
        return;
      }
      entries.push({
        ...entry,
        task,
        key: normaliseTaskKey(entry.key || task),
      });
    }
  });
  return entries;
}

function updateAttemptedTasks(existing, nextTask, iteration, limit = ATTEMPTED_TASK_LIMIT) {
  const history = normaliseAttemptedTasks(existing);
  const taskText = normaliseTaskText(nextTask);
  if (!taskText) {
    return history.slice(-limit);
  }
  const key = normaliseTaskKey(taskText);
  const trimmed = history.filter((entry) => entry.key !== key).slice(-limit);
  const entry = {
    task: taskText,
    key,
    iteration: Math.max(0, toNumber(iteration, 0)),
    timestamp: new Date().toISOString(),
  };
  return [...trimmed, entry].slice(-limit);
}

// ---------------------------------------------------------------------------
// Append-only work-log comment
// ---------------------------------------------------------------------------
// Each keepalive round appends a row to a collapsible "Work Log" comment on
// the PR.  The comment is identified by a hidden HTML marker so it can be
// found and updated across rounds.
const WORK_LOG_MARKER = '<!-- keepalive-work-log -->';

function formatWorkLogEntry({
  iteration,
  action,
  reason,
  runResult,
  agentType,
  agentFilesChanged,
  tasksCompletedDelta,
  tasksTotal,
  tasksUnchecked,
  agentCommitSha,
  gateConclusion,
  forceRetry,
}) {
  const ts = new Date().toISOString().replace('T', ' ').slice(0, 19);
  const tasksComplete = Math.max(0, (tasksTotal || 0) - (tasksUnchecked || 0));
  const iterLabel = `${iteration ?? '?'}`;
  const agent = (agentType || 'unknown').charAt(0).toUpperCase() + (agentType || 'unknown').slice(1);
  const actionLabel = `${action || 'unknown'}` + (reason ? ` (${reason})` : '');
  const files = agentFilesChanged > 0 ? `${agentFilesChanged} file(s)` : '—';
  const tasks = tasksCompletedDelta > 0 ? `+${tasksCompletedDelta}` : '0';
  const commitLink = agentCommitSha
    ? `[\`${agentCommitSha.slice(0, 7)}\`](../commit/${agentCommitSha})`
    : '—';
  const gate = gateConclusion || '—';
  const result = runResult || '—';
  const retryFlag = forceRetry ? ' **retry**' : '';
  return `| ${iterLabel} | ${ts} | ${agent} | ${actionLabel}${retryFlag} | ${result} | ${files} | ${tasks} | ${tasksComplete}/${tasksTotal ?? '?'} | ${commitLink} | ${gate} |`;
}

// Maximum number of rows in the work-log table before the oldest entries are
// trimmed.  Keeps the comment within GitHub's 65 536-char limit even with long
// action/reason strings.
const WORK_LOG_MAX_ROWS = 100;

async function appendWorkLogEntry({ github, owner, repo, prNumber, entry, core }) {
  if (!github?.rest?.issues || !prNumber) {
    return;
  }

  const tableHeader =
    '| # | Time (UTC) | Agent | Action | Result | Files | Tasks | Progress | Commit | Gate |\n' +
    '|---|------------|-------|--------|--------|-------|-------|----------|--------|------|';

  const header = [
    WORK_LOG_MARKER,
    '<details><summary><strong>Keepalive Work Log</strong> (click to expand)</summary>',
    '',
    tableHeader,
  ].join('\n');

  const footer = '\n</details>';

  // Find existing work log comment — iterate pages and stop as soon as
  // the marker is found to avoid fetching all comments on busy PRs.
  let existingComment = null;
  try {
    if (github.paginate?.iterator) {
      const iter = github.paginate.iterator(github.rest.issues.listComments, {
        owner,
        repo,
        issue_number: prNumber,
        per_page: 100,
      });
      outer: for await (const page of iter) {
        for (const comment of (page.data || [])) {
          if (comment?.body?.includes(WORK_LOG_MARKER)) {
            existingComment = comment;
            break outer;
          }
        }
      }
    } else {
      // Fallback for stubs/older Octokit without paginate.iterator
      const comments = await github.paginate(github.rest.issues.listComments, {
        owner,
        repo,
        issue_number: prNumber,
        per_page: 100,
      });
      for (let i = comments.length - 1; i >= 0; i--) {
        if (comments[i]?.body?.includes(WORK_LOG_MARKER)) {
          existingComment = comments[i];
          break;
        }
      }
    }
  } catch (err) {
    core?.warning?.(`[work-log] Failed to list comments: ${err.message}`);
    return;
  }

  if (existingComment) {
    // Append the new row before the closing </details> tag
    let body = existingComment.body || '';
    const closingIdx = body.lastIndexOf('</details>');
    if (closingIdx >= 0) {
      body = body.slice(0, closingIdx) + entry + '\n' + body.slice(closingIdx);
    } else {
      body = body + '\n' + entry;
    }

    // Trim oldest rows if the table exceeds WORK_LOG_MAX_ROWS.
    // Table rows start with '| ' and are between the header separator and
    // the closing </details>.
    const headerSepIdx = body.indexOf('|---|');
    const closingIdx2 = body.lastIndexOf('</details>');
    if (headerSepIdx >= 0 && closingIdx2 > headerSepIdx) {
      const headerEnd = body.indexOf('\n', headerSepIdx);
      if (headerEnd >= 0) {
        const tableBody = body.slice(headerEnd + 1, closingIdx2);
        const rows = tableBody.split('\n').filter((r) => r.startsWith('|'));
        if (rows.length > WORK_LOG_MAX_ROWS) {
          const trimmed = rows.slice(rows.length - WORK_LOG_MAX_ROWS);
          body =
            body.slice(0, headerEnd + 1) +
            trimmed.join('\n') +
            '\n' +
            body.slice(closingIdx2);
          core?.info?.(`[work-log] Trimmed ${rows.length - WORK_LOG_MAX_ROWS} oldest row(s)`);
        }
      }
    }

    try {
      await github.rest.issues.updateComment({
        owner,
        repo,
        comment_id: existingComment.id,
        body,
      });
    } catch (err) {
      core?.warning?.(`[work-log] Failed to update comment: ${err.message}`);
    }
  } else {
    // Create the work log comment
    const body = header + '\n' + entry + footer;
    try {
      await github.rest.issues.createComment({
        owner,
        repo,
        issue_number: prNumber,
        body,
      });
    } catch (err) {
      core?.warning?.(`[work-log] Failed to create comment: ${err.message}`);
    }
  }
}

function resolveDurationMs({ durationMs, startTs }) {
  if (Number.isFinite(durationMs)) {
    return Math.max(0, Math.floor(durationMs));
  }
  if (!Number.isFinite(startTs)) {
    return 0;
  }
  const startMs = startTs > 1e12 ? startTs : startTs * 1000;
  const delta = Date.now() - startMs;
  return Math.max(0, Math.floor(delta));
}

// getGithubApiCache is now the single shared factory from
// github-api-cache-client.js (sentinel __githubApiCache).

async function fetchPullRequestCached({ github, context, prNumber, core }) {
  if (!github?.rest?.pulls?.get || !context?.repo?.owner || !context?.repo?.repo) {
    return null;
  }
  if (!Number.isFinite(prNumber) || prNumber <= 0) {
    return null;
  }
  const owner = context.repo.owner;
  const repo = context.repo.repo;
  const cache = getGithubApiCache({ github, core });
  const key = cache.buildPrCacheKey({ owner, repo, number: prNumber, resource: 'pulls.get' });
  return cache.getOrSet({
    key,
    fetcher: async () => {
      const { data } = await github.rest.pulls.get({
        owner,
        repo,
        pull_number: prNumber,
      });
      return data;
    },
  });
}

async function fetchPrFilesCached({ github, context, prNumber, core }) {
  if (!github?.rest?.pulls?.listFiles || !context?.repo?.owner || !context?.repo?.repo) {
    return [];
  }
  if (!Number.isFinite(prNumber) || prNumber <= 0) {
    return [];
  }
  const owner = context.repo.owner;
  const repo = context.repo.repo;
  const cache = getGithubApiCache({ github, core });
  const key = cache.buildPrCacheKey({ owner, repo, number: prNumber, resource: 'pulls.listFiles' });
  return cache.getOrSet({
    key,
    fetcher: async () => {
      const params = {
        owner,
        repo,
        pull_number: prNumber,
        per_page: 100,
      };
      if (typeof github.paginate === 'function') {
        const files = await github.paginate(github.rest.pulls.listFiles, params);
        return Array.isArray(files) ? files : [];
      }
      const { data } = await github.rest.pulls.listFiles(params);
      return Array.isArray(data) ? data : [];
    },
  });
}

async function fetchPrLabels({ github, context, prNumber, core }) {
  if (!github?.rest?.pulls?.get || !context?.repo?.owner || !context?.repo?.repo) {
    return [];
  }
  if (!Number.isFinite(prNumber) || prNumber <= 0) {
    return [];
  }
  try {
    const pr = await fetchPullRequestCached({ github, context, prNumber, core });
    const rawLabels = Array.isArray(pr?.labels) ? pr.labels : [];
    return rawLabels.map((label) => normalise(label?.name).toLowerCase()).filter(Boolean);
  } catch (error) {
    if (core) {
      core.info(`Failed to fetch PR labels for timeout config: ${error.message}`);
    }
    return [];
  }
}

async function fetchRepoVariables({ github, context, core, names = [] }) {
  if (!github?.rest?.actions?.listRepoVariables || !context?.repo?.owner || !context?.repo?.repo) {
    return {};
  }

  const wanted = new Set((names || []).map((name) => normalise(name)).filter(Boolean));
  if (!wanted.size) {
    return {};
  }

  const results = {};
  let page = 1;
  const perPage = 100;

  try {
    while (true) {
      const { data } = await github.rest.actions.listRepoVariables({
        owner: context.repo.owner,
        repo: context.repo.repo,
        per_page: perPage,
        page,
      });
      const variables = Array.isArray(data?.variables) ? data.variables : [];
      for (const variable of variables) {
        const name = normalise(variable?.name);
        if (!wanted.has(name)) {
          continue;
        }
        results[name] = normalise(variable?.value);
      }
      if (variables.length < perPage || Object.keys(results).length === wanted.size) {
        break;
      }
      page += 1;
    }
  } catch (error) {
    if (core) {
      core.debug(`Repository variables not accessible for timeout config (using defaults): ${error.message}`);
    }
  }

  return results;
}

async function resolveWorkflowRunStartMs({ github, context, core }) {
  const payloadStartedAt =
    context?.payload?.workflow_run?.run_started_at ??
    context?.payload?.workflow_run?.created_at;
  if (payloadStartedAt) {
    const parsed = Date.parse(payloadStartedAt);
    if (Number.isFinite(parsed)) {
      return parsed;
    }
  }

  if (!github?.rest?.actions?.getWorkflowRun) {
    return null;
  }
  const runId = context?.runId || context?.run_id;
  if (!runId || !context?.repo?.owner || !context?.repo?.repo) {
    return null;
  }
  try {
    const { data } = await github.rest.actions.getWorkflowRun({
      owner: context.repo.owner,
      repo: context.repo.repo,
      run_id: runId,
    });
    const startedAt = data?.run_started_at;
    if (!startedAt) {
      return null;
    }
    const parsed = Date.parse(startedAt);
    return Number.isFinite(parsed) ? parsed : null;
  } catch (error) {
    if (core) {
      core.info(`Failed to fetch workflow run start time: ${error.message}`);
    }
    return null;
  }
}

async function resolveElapsedMs({ github, context, inputs, core }) {
  const durationMs = resolveDurationMs({
    durationMs: toOptionalNumber(
      inputs?.elapsed_ms ??
      inputs?.elapsedMs ??
      inputs?.duration_ms ??
      inputs?.durationMs
    ),
    startTs: toOptionalNumber(inputs?.start_ts ?? inputs?.startTs),
  });
  if (durationMs > 0) {
    return durationMs;
  }
  const runStartMs = await resolveWorkflowRunStartMs({ github, context, core });
  if (!Number.isFinite(runStartMs)) {
    return 0;
  }
  return Math.max(0, Date.now() - runStartMs);
}

function buildTimeoutStatus({
  timeoutConfig,
  elapsedMs,
  warningRatio = 0.8,
  warningRemainingMs = 5 * 60 * 1000,
} = {}) {
  const resolvedMinutes = Number.isFinite(timeoutConfig?.resolvedMinutes)
    ? timeoutConfig.resolvedMinutes
    : null;
  const timeoutMs = Number.isFinite(resolvedMinutes) ? resolvedMinutes * 60 * 1000 : null;
  const elapsedSafe = Number.isFinite(elapsedMs) && elapsedMs > 0 ? elapsedMs : null;
  let remainingMs = null;
  let usageRatio = null;
  let warning = null;

  if (timeoutMs && elapsedSafe !== null) {
    remainingMs = Math.max(0, timeoutMs - elapsedSafe);
    usageRatio = Math.min(1, elapsedSafe / timeoutMs);
    const remainingMinutes = Math.ceil(remainingMs / 60000);
    const usagePercent = Math.round(usageRatio * 100);
    const thresholdPercent = Number.isFinite(warningRatio) ? Math.round(warningRatio * 100) : null;
    const thresholdRemainingMinutes = Number.isFinite(warningRemainingMs)
      ? Math.ceil(warningRemainingMs / 60000)
      : null;
    const warnByRatio = usageRatio >= warningRatio;
    const warnByRemaining = remainingMs <= warningRemainingMs;
    if (warnByRatio || warnByRemaining) {
      warning = {
        percent: usagePercent,
        remaining_minutes: remainingMinutes,
        threshold_percent: thresholdPercent,
        threshold_remaining_minutes: thresholdRemainingMinutes,
        reason: warnByRemaining ? 'remaining' : 'usage',
      };
    }
  }

  return {
    defaultMinutes: timeoutConfig?.defaultMinutes ?? null,
    extendedMinutes: timeoutConfig?.extendedMinutes ?? null,
    overrideMinutes: timeoutConfig?.overrideMinutes ?? null,
    resolvedMinutes,
    source: timeoutConfig?.source ?? '',
    label: timeoutConfig?.label ?? null,
    timeoutMs,
    elapsedMs: elapsedSafe,
    remainingMs,
    usageRatio,
    warning,
  };
}

function resolveTimeoutWarningConfig({ inputs = {}, env = process.env, variables = {} } = {}) {
  const warningMinutes = toOptionalNumber(
    inputs.timeout_warning_minutes ??
    inputs.timeoutWarningMinutes ??
    env.WORKFLOW_TIMEOUT_WARNING_MINUTES ??
    variables.WORKFLOW_TIMEOUT_WARNING_MINUTES ??
    env.TIMEOUT_WARNING_MINUTES ??
    variables.TIMEOUT_WARNING_MINUTES
  );
  const warningRatioRaw = toOptionalNumber(
    inputs.timeout_warning_ratio ??
    inputs.timeoutWarningRatio ??
    env.WORKFLOW_TIMEOUT_WARNING_RATIO ??
    variables.WORKFLOW_TIMEOUT_WARNING_RATIO ??
    env.TIMEOUT_WARNING_RATIO ??
    variables.TIMEOUT_WARNING_RATIO
  );
  const warningRatio = normaliseWarningRatio(warningRatioRaw);
  const config = {};
  if (Number.isFinite(warningMinutes) && warningMinutes > 0) {
    config.warningRemainingMs = warningMinutes * 60 * 1000;
  }
  if (Number.isFinite(warningRatio) && warningRatio > 0 && warningRatio <= 1) {
    config.warningRatio = warningRatio;
  }
  return config;
}

function resolveTimeoutInputs({ inputs = {}, context } = {}) {
  const payloadInputs = context?.payload?.inputs;
  if (!payloadInputs || typeof payloadInputs !== 'object') {
    return inputs;
  }
  return { ...payloadInputs, ...inputs };
}

function formatTimeoutMinutes(minutes) {
  if (!Number.isFinite(minutes)) {
    return '0';
  }
  return String(Math.max(0, Math.round(minutes)));
}

function formatTimeoutUsage({ elapsedMs, usageRatio, remainingMs }) {
  if (!Number.isFinite(elapsedMs) || !Number.isFinite(usageRatio)) {
    return '';
  }
  const elapsedMinutes = Math.floor(elapsedMs / 60000);
  const usagePercent = Math.round(usageRatio * 100);
  const remainingMinutes = Number.isFinite(remainingMs)
    ? Math.ceil(Math.max(0, remainingMs) / 60000)
    : null;
  if (remainingMinutes === null) {
    return `${elapsedMinutes}m elapsed (${usagePercent}%)`;
  }
  return `${elapsedMinutes}m elapsed (${usagePercent}%, ${remainingMinutes}m remaining)`;
}

function formatTimeoutWarning(warning) {
  if (!warning || typeof warning !== 'object') {
    return '';
  }
  const percent = Number.isFinite(warning.percent) ? warning.percent : null;
  const remaining = Number.isFinite(warning.remaining_minutes) ? warning.remaining_minutes : null;
  const reason = warning.reason === 'remaining' ? 'remaining threshold' : 'usage threshold';
  const parts = [];
  if (percent !== null) {
    parts.push(`${percent}% consumed`);
  }
  if (remaining !== null) {
    parts.push(`${remaining}m remaining`);
  }
  if (!parts.length) {
    return '';
  }
  return `${parts.join(', ')} (${reason})`;
}

function buildMetricsRecord({
  prNumber,
  iteration,
  action,
  errorCategory,
  durationMs,
  tasksTotal,
  tasksComplete,
  capabilityBundles,
}) {
  const capabilityResult = capabilityBundles && typeof capabilityBundles === 'object'
    ? capabilityBundles
    : { applied: [], rejected: [] };
  const applied = Array.isArray(capabilityResult.applied)
    ? capabilityResult.applied.filter((bundle) => bundle && typeof bundle === 'object' && !Array.isArray(bundle))
    : [];
  const rejected = Array.isArray(capabilityResult.rejected)
    ? capabilityResult.rejected.filter((bundle) => bundle && typeof bundle === 'object' && !Array.isArray(bundle))
    : [];
  return {
    pr_number: toNumber(prNumber, 0),
    iteration: Math.max(1, toNumber(iteration, 0)),
    timestamp: new Date().toISOString(),
    action: normalise(action) || 'unknown',
    error_category: normalise(errorCategory) || 'none',
    duration_ms: Math.max(0, toNumber(durationMs, 0)),
    tasks_total: Math.max(0, toNumber(tasksTotal, 0)),
    tasks_complete: Math.max(0, toNumber(tasksComplete, 0)),
    capability_bundle_ids: applied.map((bundle) => normalise(bundle.capability_id)).filter(Boolean),
    capability_bundle_hashes: applied.map((bundle) => normalise(bundle.content_hash)).filter(Boolean),
    capability_gate_versions: applied
      .flatMap((bundle) => [
        ...(Array.isArray(bundle.gate_versions) ? bundle.gate_versions : []),
        ...(Array.isArray(bundle.playbooks) ? bundle.playbooks : []),
      ])
      .map(normalise)
      .filter(Boolean),
    capability_rejection_reasons: rejected
      .map((bundle) => normalise(bundle.reason))
      .filter(Boolean),
  };
}

function parseCapabilityBundlesInput(value) {
  const raw = normalise(value);
  if (!raw) {
    return { applied: [], rejected: [] };
  }
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { applied: [], rejected: [{ reason: 'invalid-capability-bundles-json' }] };
    }
    return {
      applied: Array.isArray(parsed.applied) ? parsed.applied : [],
      rejected: Array.isArray(parsed.rejected) ? parsed.rejected : [],
    };
  } catch {
    return { applied: [], rejected: [{ reason: 'invalid-capability-bundles-json' }] };
  }
}

function emitMetricsRecord({ core, record }) {
  if (core && typeof core.setOutput === 'function') {
    core.setOutput('metrics_record_json', JSON.stringify(record));
  }
}

function resolveMetricsPath(inputs) {
  const explicitPath = normalise(
    inputs.metrics_path ??
    inputs.metricsPath ??
    process.env.KEEPALIVE_METRICS_PATH ??
    process.env.keepalive_metrics_path
  );
  if (explicitPath) {
    return explicitPath;
  }
  const githubActions = normalise(process.env.GITHUB_ACTIONS).toLowerCase();
  const workspace = normalise(process.env.GITHUB_WORKSPACE);
  if (githubActions === 'true' && workspace) {
    return path.join(workspace, 'keepalive-metrics.ndjson');
  }
  return '';
}

async function appendMetricsRecord({ core, record, metricsPath }) {
  const targetPath = normalise(metricsPath);
  if (!targetPath) {
    return;
  }
  try {
    const absolutePath = path.resolve(targetPath);
    await fs.promises.mkdir(path.dirname(absolutePath), { recursive: true });
    await fs.promises.appendFile(absolutePath, `${JSON.stringify(record)}\n`, 'utf8');
  } catch (error) {
    if (core && typeof core.warning === 'function') {
      core.warning(`keepalive metrics write failed: ${error.message}`);
    }
  }
}

async function writeStepSummary({
  core,
  iteration,
  maxIterations,
  tasksTotal,
  tasksUnchecked,
  tasksCompletedDelta,
  agentFilesChanged,
  outcome,
}) {
  if (!core?.summary || typeof core.summary.addRaw !== 'function') {
    return;
  }
  const total = Number.isFinite(tasksTotal) ? tasksTotal : 0;
  const unchecked = Number.isFinite(tasksUnchecked) ? tasksUnchecked : 0;
  const completed = Math.max(0, total - unchecked);
  const iterationLabel = maxIterations > 0 ? `${iteration}/${maxIterations}` : `${iteration}/∞`;
  const filesChanged = Number.isFinite(agentFilesChanged) ? agentFilesChanged : 0;
  const delta = Number.isFinite(tasksCompletedDelta) ? tasksCompletedDelta : null;
  const rows = [
    `| Iteration | ${iterationLabel} |`,
    `| Tasks completed | ${completed}/${total} |`,
  ];
  if (delta !== null) {
    rows.push(`| Tasks completed this run | ${delta} |`);
  }
  rows.push(`| Files changed | ${filesChanged} |`);
  rows.push(`| Outcome | ${outcome || 'unknown'} |`);
  const summaryLines = [
    '### Keepalive iteration summary',
    '',
    '| Field | Value |',
    '| --- | --- |',
    ...rows,
  ];
  await core.summary.addRaw(summaryLines.join('\n')).addEOL().write();
}

function countCheckboxes(markdown) {
  // Apply parent-child cascade before counting so that checked parents
  // automatically cascade to their indented children.
  const cascaded = cascadeParentCheckboxes(String(markdown || ''));
  const result = { total: 0, checked: 0, unchecked: 0 };
  const regex = /(?:^|\n)\s*(?:[-*+]|\d+[.)])\s*\[( |x|X)\]/g;
  let match;
  while ((match = regex.exec(cascaded)) !== null) {
    result.total += 1;
    if ((match[1] || '').toLowerCase() === 'x') {
      result.checked += 1;
    } else {
      result.unchecked += 1;
    }
  }
  return result;
}

// Heading patterns that indicate an acceptance criteria section.
// Cascade is disabled inside these sections — each acceptance criterion
// must be independently verified, not auto-checked by parent cascade.
const ACCEPTANCE_HEADING_PATTERNS = [
  /acceptance\s*criteria/i,
  /definition\s*of\s*done/i,
  /done\s*criteria/i,
  // A bare `Acceptance` heading (issue_scope_parser alias), anchored so `Acceptance notes` does not match.
  /^acceptance$/i,
];

function isAcceptanceHeading(line) {
  const stripped = line.replace(/^\s*#{1,6}\s+/, '').replace(/\*\*|__/g, '').replace(/:?\s*$/, '').trim();
  return ACCEPTANCE_HEADING_PATTERNS.some(pattern => pattern.test(stripped));
}

/**
 * Cascade checked parent checkboxes to their indented children.
 *
 * When a parent checkbox line is checked (`[x]`), all immediately following
 * lines that are indented deeper and contain unchecked checkboxes (`[ ]`) are
 * also checked.  The cascade stops when a line at the same or lesser
 * indentation as the parent is encountered.
 *
 * IMPORTANT: Cascade is disabled inside acceptance criteria sections.
 * Acceptance criteria must each be independently verified — auto-cascading
 * from a checked parent would mark criteria as met without actual verification.
 *
 * This solves the bookkeeping problem where top-level tasks get checked off
 * (because Codex completes the work and the reconciler matches the parent),
 * but the automatically-generated sub-tasks ("Define scope for: …",
 * "Implement focused slice for: …", "Validate focused slice for: …") remain
 * unchecked — causing the keepalive loop to believe work remains.
 *
 * @param {string} body - Markdown text (typically the PR body or task section).
 * @returns {string} The body with sub-task checkboxes cascaded from checked parents.
 */
function cascadeParentCheckboxes(body) {
  if (!body) return body;
  const lines = body.split('\n');
  const result = [];
  // Track the indentation level of the most recent checked parent (if any).
  // null means we are not inside a cascading region.
  let parentIndent = null;
  // Track whether we are inside a fenced code block (``` or ~~~).
  let inCodeBlock = false;
  // Track whether we are inside an acceptance criteria section.
  // When true, cascade is suppressed — each criterion must be independently checked.
  let inAcceptanceSection = false;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    // Detect code fence boundaries — reset cascade and skip contents.
    if (/^\s*(`{3,}|~{3,})/.test(line)) {
      inCodeBlock = !inCodeBlock;
      parentIndent = null;
      result.push(line);
      continue;
    }
    if (inCodeBlock) {
      result.push(line);
      continue;
    }

    // Detect section boundaries from headings
    if (/^#{1,6}\s/.test(line)) {
      parentIndent = null;
      if (isAcceptanceHeading(line)) {
        inAcceptanceSection = true;
      } else {
        // Any other heading exits the acceptance section
        inAcceptanceSection = false;
      }
      result.push(line);
      continue;
    }

    // Match checkbox lines: optional indent, bullet, [x] or [ ]
    const cbMatch = line.match(/^(\s*)([-*+]|\d+[.)])\s*\[([ xX])\]\s*/);
    if (!cbMatch) {
      // Non-checkbox line — reset cascade if it's a blank section break
      if (/^\s*$/.test(line)) {
        parentIndent = null;
      }
      result.push(line);
      continue;
    }

    // Inside acceptance criteria — never cascade, preserve all checkboxes as-is
    if (inAcceptanceSection) {
      result.push(line);
      continue;
    }

    const indent = cbMatch[1].length;
    const checked = cbMatch[3].toLowerCase() === 'x';

    if (parentIndent !== null && indent > parentIndent) {
      // This is a child of the current checked parent — cascade the check
      if (!checked) {
        result.push(line.replace(/\[\s+\]/, '[x]'));
      } else {
        result.push(line);
      }
      continue;
    }

    // This line is at the same or lesser indentation — it may be a new parent
    parentIndent = null;
    if (checked) {
      parentIndent = indent;
    }
    result.push(line);
  }

  return result.join('\n');
}

function normaliseChecklistSection(content) {
  const raw = String(content || '');
  if (!raw.trim()) {
    return raw;
  }
  const lines = raw.split('\n');
  let mutated = false;

  const updated = lines.map((line) => {
    // Match bullet points (-, *, +) or numbered lists, for example: 1., 2., 3. or 1), 2), 3).
    const match = line.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
    if (!match) {
      return line;
    }
    const [, indent, bullet, remainderRaw] = match;
    const remainder = remainderRaw.trim();
    if (!remainder) {
      return line;
    }
    // If already a checkbox, preserve it
    if (/^\[[ xX]\]/.test(remainder)) {
      return `${indent}${bullet} ${remainder}`;
    }

    mutated = true;
    return `${indent}${bullet} [ ] ${remainder}`;
  });
  return mutated ? updated.join('\n') : raw;
}

function normaliseChecklistSections(sections = {}) {
  return {
    ...sections,
    tasks: normaliseChecklistSection(sections.tasks),
    acceptance: normaliseChecklistSection(sections.acceptance),
  };
}

function classifyFailureDetails({ action, runResult, summaryReason, agentExitCode, agentSummary }) {
  const runFailed = action === 'run' && runResult && runResult !== 'success';
  const shouldClassify = runFailed || (action && action !== 'run' && summaryReason);
  if (!shouldClassify) {
    return { category: '', type: '', recovery: '', message: '' };
  }

  const message = [agentSummary, summaryReason, runResult].filter(Boolean).join(' ');
  const errorInfo = classifyError({ message, code: agentExitCode });
  let category = errorInfo.category;
  const isGateCancelled = summaryReason.startsWith('gate-cancelled');

  // If the agent runner reports failure with exit code 0, that strongly suggests
  // an infrastructure/control-plane hiccup rather than a code/tool failure.
  if (
    runFailed &&
    summaryReason === 'agent-run-failed' &&
    (!agentExitCode || agentExitCode === '0') &&
    category !== ERROR_CATEGORIES.auth
  ) {
    category = ERROR_CATEGORIES.transient;
  }

  // Detect dirty git state issues - agent saw unexpected changes before starting.
  // These are typically workflow artifacts (.workflows-lib, agent session *.jsonl)
  // that should have been cleaned up but weren't. Classify as transient.
  const dirtyGitPatterns = [
    /unexpected\s*changes/i,
    /\.workflows-lib.*modified/i,
    /codex-session.*untracked/i, // Codex-specific session artifact pattern
    /agent-session.*untracked/i,
    /existing\s*changes/i,
    /how\s*would\s*you\s*like\s*me\s*to\s*proceed/i,
    /before\s*making\s*edits/i,
  ];
  if (dirtyGitPatterns.some(pattern => pattern.test(message))) {
    category = ERROR_CATEGORIES.transient;
  }

  if (runFailed && (runResult === 'cancelled' || runResult === 'skipped')) {
    category = ERROR_CATEGORIES.transient;
  }
  if (!runFailed && isGateCancelled) {
    category = ERROR_CATEGORIES.transient;
  }

  let type = '';
  if (runFailed) {
    if (category === ERROR_CATEGORIES.transient) {
      type = 'infrastructure';
    } else if (agentExitCode && agentExitCode !== '0') {
      type = 'agent';
    } else {
      type = 'infrastructure';
    }
  } else {
    type = 'infrastructure';
  }


  return {
    category,
    type,
    recovery: errorInfo.recovery,
    message: errorInfo.message,
  };
}

const SOURCE_CONTEXT_HEADINGS = new Set(['context for agent']);

function isCodeFenceLine(line) {
  return /^(`{3,}|~{3,})/.test(String(line || '').trim());
}

function parseHeading(line) {
  const match = String(line || '').match(/^\s*(#{1,6})\s+(.*)$/);
  if (!match) {
    return null;
  }
  const level = match[1].length;
  const title = match[2].replace(/\s*:\s*$/, '').trim();
  if (!title) {
    return null;
  }
  return { level, title };
}

function isSourceHeading(title) {
  return /^source\b/i.test(title);
}

function isSourceContinuationHeading(title) {
  return SOURCE_CONTEXT_HEADINGS.has(String(title || '').toLowerCase());
}

/**
 * Extract Source section from PR/issue body that contains links to parent issues/PRs.
 * @param {string} body - PR or issue body text
 * @returns {string|null} Source section content or null if not found
 */
function extractSourceSection(body) {
  const text = String(body || '');
  if (!text.trim()) {
    return null;
  }

  const lines = text.split('\n');
  let insideCodeBlock = false;
  let startIndex = -1;
  let sourceLevel = null;

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (isCodeFenceLine(line)) {
      insideCodeBlock = !insideCodeBlock;
      continue;
    }
    if (insideCodeBlock) {
      continue;
    }
    const heading = parseHeading(line);
    if (heading && isSourceHeading(heading.title)) {
      startIndex = i + 1;
      sourceLevel = heading.level;
      break;
    }
  }

  if (startIndex < 0 || sourceLevel === null) {
    return null;
  }

  const captured = [];
  insideCodeBlock = false;

  for (let i = startIndex; i < lines.length; i += 1) {
    const line = lines[i];
    if (isCodeFenceLine(line)) {
      insideCodeBlock = !insideCodeBlock;
      captured.push(line);
      continue;
    }
    if (!insideCodeBlock) {
      const heading = parseHeading(line);
      if (heading && heading.level <= sourceLevel && !isSourceContinuationHeading(heading.title)) {
        break;
      }
    }
    captured.push(line);
  }

  const content = captured.join('\n').trim();
  if (content && /#\d+|github\.com/i.test(content)) {
    return content;
  }
  return null;
}

function extractChecklistItems(markdown) {
  const items = [];
  const content = String(markdown || '');
  const regex = /(?:^|\n)\s*(?:[-*+]|\d+[.)])\s*\[( |x|X)\]\s*(.+)/g;
  let match;
  while ((match = regex.exec(content)) !== null) {
    const checked = (match[1] || '').toLowerCase() === 'x';
    const text = normaliseTaskText(match[2] || '');
    if (text) {
      items.push({ text, checked });
    }
  }
  return items;
}

const STATUS_METRIC_LABELS = new Set([
  'updated',
  'repos checked',
  'open sync prs',
  'open dependabot prs',
  'active review threads queued',
  'items needing local codex',
  'actionable local codex items',
  'claimable local codex items',
  'source-fixed candidates',
  'superseded sync candidates',
  'finished local results without published source changes',
  'claimed local codex items',
  'next claim lease expires',
]);

function normaliseChecklistText(value) {
  return normaliseTaskText(value)
    .replace(/`([^`]+)`/g, '$1')
    .replace(/[*_~]/g, '')
    .trim()
    .toLowerCase();
}

function isStatusMetricChecklistItem(text) {
  const normalized = normaliseChecklistText(text);
  if (!normalized || !normalized.includes(':')) {
    return false;
  }
  const [labelRaw, ...valueParts] = normalized.split(':');
  const label = labelRaw.trim();
  const value = valueParts.join(':').trim();
  if (!label || !value) {
    return false;
  }
  if (!STATUS_METRIC_LABELS.has(label)) {
    return false;
  }
  return true;
}

function isPlaceholderChecklistItem(text) {
  const normalized = normaliseChecklistText(text);
  if (!normalized) {
    return true;
  }
  if (normalized.includes('section missing from source issue')) {
    return true;
  }
  if (/^no tasks defined\.?$/.test(normalized)) {
    return true;
  }
  if (/^no acceptance criteria defined\.?$/.test(normalized)) {
    return true;
  }
  return false;
}

function isActionableChecklistItemText(text) {
  return !isStatusMetricChecklistItem(text) && !isPlaceholderChecklistItem(text);
}

const SOURCE_ISSUE_DETAILS_SUMMARY_RE = /^(?:full issue text|original issue)$/i;

function isAdditionalPrTasksHeading(line) {
  const heading = String(line || '').trim().match(/^(#{1,6})\s+(.+)$/);
  if (!heading) return null;
  const level = heading[1].length;
  const title = heading[2].trim();
  if (level === 3 && /^additional pr tasks$/i.test(title)) {
    return 'enter';
  }
  if (level <= 3) {
    return 'exit';
  }
  return null;
}

function maskInlineCodeSpansForHtmlScan(text) {
  // A Markdown code span closes with a backtick run of the same length.
  // Preserve offsets for slicing the original line around HTML tags.
  const codeSpan = /\\[\\`]|(?<!`)(`+)(?!`)(.*?)(?<!`)\1(?!`)/g;
  return text.replace(codeSpan, (match, delimiter, content) => (
    delimiter ? `${delimiter}${' '.repeat(content.length)}${delimiter}` : match
  ));
}

function advanceSourceIssueDetailsState(line, state) {
  const text = String(line || '');
  const applySummaryLabel = (rawLabel) => {
    const top = state.stack[state.stack.length - 1];
    if (!top || !top.awaitingSummary) return;
    top.awaitingSummary = false;
    const label = String(rawLabel || '').replace(/<[^>]+>/g, '').trim();
    if (SOURCE_ISSUE_DETAILS_SUMMARY_RE.test(label)) {
      top.isSourceIssueCopy = true;
    }
  };

  let remaining = text;
  if (state.pendingSummary !== null) {
    const closeIdx = maskInlineCodeSpansForHtmlScan(remaining).search(/<\/summary>/i);
    if (closeIdx < 0) {
      state.pendingSummary += ` ${remaining}`;
      return;
    }
    state.pendingSummary += ` ${remaining.slice(0, closeIdx)}`;
    applySummaryLabel(state.pendingSummary);
    state.pendingSummary = null;
    remaining = remaining.slice(closeIdx + '</summary>'.length);
  }

  let cursor = 0;
  const tagRe = /<details\b[^>]*>|<\/details>|<summary\b[^>]*>([\s\S]*?)<\/summary>|<summary\b[^>]*>/gi;
  const scanRemaining = maskInlineCodeSpansForHtmlScan(remaining);
  let match;
  while ((match = tagRe.exec(scanRemaining)) !== null) {
    const before = remaining.slice(cursor, match.index).trim();
    if (before && state.stack.length > 0) {
      state.stack[state.stack.length - 1].awaitingSummary = false;
    }
    const token = match[0].toLowerCase();
    if (token.startsWith('<details')) {
      state.stack.push({ isSourceIssueCopy: false, awaitingSummary: true });
    } else if (token.startsWith('</details')) {
      state.stack.pop();
    } else if (match[1] !== undefined) {
      applySummaryLabel(match[1]);
    } else {
      state.pendingSummary = remaining.slice(match.index + match[0].length);
      return;
    }
    cursor = match.index + match[0].length;
  }
  const tail = remaining.slice(cursor).trim();
  if (tail && state.stack.length > 0) {
    state.stack[state.stack.length - 1].awaitingSummary = false;
  }
}

function isAutomationWrittenTaskEcho(
  item,
  checkedCanonicalTaskKeys,
  { inCollapsedSourceIssueCopy, inAdditionalPrTasks },
) {
  if (!item || item.checked || !isActionableChecklistItemText(item.text)) {
    return false;
  }
  if (!checkedCanonicalTaskKeys.has(normaliseTaskKey(item.text))) {
    return false;
  }
  return Boolean(inCollapsedSourceIssueCopy || inAdditionalPrTasks);
}

function stripAutomationTaskEchoesFromTasksSection(tasksMarkdown, acceptanceMarkdown) {
  const lines = String(tasksMarkdown || '').split('\n');
  const checkedCanonicalTaskKeys = new Set(
    extractChecklistItems(acceptanceMarkdown)
      .filter((item) => item.checked && isActionableChecklistItemText(item.text))
      .map((item) => normaliseTaskKey(item.text)),
  );
  let inAdditional = false;
  let hasAdditionalSection = false;
  for (const line of lines) {
    const headingState = isAdditionalPrTasksHeading(line);
    if (headingState === 'enter') {
      inAdditional = true;
      hasAdditionalSection = true;
      continue;
    }
    if (headingState === 'exit') {
      inAdditional = false;
    }
    if (!inAdditional) {
      const item = extractChecklistItems(line)[0];
      if (item && item.checked && isActionableChecklistItemText(item.text)) {
        checkedCanonicalTaskKeys.add(normaliseTaskKey(item.text));
      }
    }
  }
  if (!hasAdditionalSection) {
    return { tasks: String(tasksMarkdown || ''), checkedCanonicalTaskKeys };
  }

  const kept = [];
  let pendingAdditionalHeading = null;
  let pendingAdditionalLines = [];
  let skippingContinuation = false;
  const flushAdditional = () => {
    if (pendingAdditionalHeading === null) return;
    if (pendingAdditionalLines.some((entry) => entry.trim())) {
      kept.push(pendingAdditionalHeading, ...pendingAdditionalLines);
    }
    pendingAdditionalHeading = null;
    pendingAdditionalLines = [];
    skippingContinuation = false;
  };

  inAdditional = false;
  for (const line of lines) {
    const headingState = isAdditionalPrTasksHeading(line);
    if (headingState === 'enter') {
      flushAdditional();
      inAdditional = true;
      pendingAdditionalHeading = line;
      continue;
    }
    if (headingState === 'exit') {
      flushAdditional();
      inAdditional = false;
      kept.push(line);
      continue;
    }
    if (!inAdditional) {
      kept.push(line);
      continue;
    }
    const item = extractChecklistItems(line)[0];
    if (item) {
      const echo = isAutomationWrittenTaskEcho(item, checkedCanonicalTaskKeys, {
        inCollapsedSourceIssueCopy: false,
        inAdditionalPrTasks: true,
      });
      skippingContinuation = echo;
      if (!echo) {
        pendingAdditionalLines.push(line);
      }
    } else if (skippingContinuation && /^\s+\S/.test(line)) {
      continue;
    } else {
      skippingContinuation = false;
      pendingAdditionalLines.push(line);
    }
  }
  flushAdditional();
  return {
    tasks: kept.join('\n').replace(/\n{3,}/g, '\n\n').trim(),
    checkedCanonicalTaskKeys,
  };
}

// The source-derived summary remains the canonical section parser input, but
// visible checkboxes outside it must also reach both dispatch and live reporting.
function parseKeepaliveChecklistSections(body) {
  body = stripPrTemplateControls(stripAutoGeneratedReleaseNotes(body));
  const sections = normaliseChecklistSections(parseScopeTasksAcceptanceSections(body));
  for (const key of ['tasks', 'acceptance']) {
    sections[key] = visibleChecklistContent(sections[key]);
  }
  const canonicalTasks = stripAutomationTaskEchoesFromTasksSection(sections.tasks, sections.acceptance);
  sections.tasks = canonicalTasks.tasks;
  const { checkedCanonicalTaskKeys } = canonicalTasks;
  const outside = String(body || '').replace(
    /<!-- auto-status-summary:start -->[\s\S]*?<!-- auto-status-summary:end -->/g, '',
  );
  const itemKey = (item) => `${item.checked}:${normaliseTaskKey(item.text)}`;
  const represented = outside === String(body || '')
    ? new Set(extractChecklistItems([sections.tasks, sections.acceptance].join('\n')).map(itemKey))
    : new Set();
  const additional = [];
  let capturing = false;
  const detailsState = { stack: [], pendingSummary: null };
  let additionalPrTasksDepth = null;
  let additionalPrTasksHasChecklistItem = false;
  for (const line of visibleChecklistContent(outside).split('\n')) {
    advanceSourceIssueDetailsState(line, detailsState);
    if (additionalPrTasksDepth !== null && detailsState.stack.length !== additionalPrTasksDepth) {
      additionalPrTasksDepth = null;
      additionalPrTasksHasChecklistItem = false;
    }
    const headingState = isAdditionalPrTasksHeading(line);
    if (headingState === 'enter') {
      additionalPrTasksDepth = detailsState.stack.length;
      additionalPrTasksHasChecklistItem = false;
    } else if (headingState === 'exit') {
      additionalPrTasksDepth = null;
      additionalPrTasksHasChecklistItem = false;
    }
    const item = extractChecklistItems(line)[0];
    if (additionalPrTasksDepth !== null && line.trim() && headingState !== 'enter'
      && (/^#{1,6}\s/.test(line.trim())
        || (additionalPrTasksHasChecklistItem && !item && !/^\s+\S/.test(line)))) {
      additionalPrTasksDepth = null;
      additionalPrTasksHasChecklistItem = false;
    }
    if (additionalPrTasksDepth !== null && item) {
      additionalPrTasksHasChecklistItem = true;
    }
    const echoContext = {
      inCollapsedSourceIssueCopy: detailsState.stack.some((frame) => frame.isSourceIssueCopy),
      inAdditionalPrTasks: additionalPrTasksDepth !== null,
    };
    if (item) {
      const echo = isAutomationWrittenTaskEcho(item, checkedCanonicalTaskKeys, echoContext);
      capturing = !echo
        && isActionableChecklistItemText(item.text)
        && !represented.has(itemKey(item));
      if (capturing) additional.push(line);
    } else if (capturing && /^\s+\S/.test(line)) {
      additional.push(line);
    } else {
      capturing = false;
    }
  }
  if (additional.length) {
    sections.tasks = [sections.tasks, '### Additional PR tasks', additional.join('\n')]
      .filter(Boolean).join('\n\n');
  }
  return sections;
}

function toActionableChecklistCounts(markdown) {
  const actionable = extractChecklistItems(markdown).filter((item) => isActionableChecklistItemText(item.text));
  const checked = actionable.filter((item) => item.checked).length;
  const total = actionable.length;
  return {
    total,
    checked,
    unchecked: Math.max(0, total - checked),
  };
}

function buildTaskProgressSnapshot(body) {
  const sections = parseKeepaliveChecklistSections(body);
  const identities = [];
  let completed = 0;
  for (const [section, markdown] of [
    ['tasks', sections.tasks || ''],
    ['acceptance', sections.acceptance || ''],
  ]) {
    const actionable = extractChecklistItems(markdown)
      .filter((item) => isActionableChecklistItemText(item.text));
    for (const item of actionable) {
      identities.push(`${section}:${normaliseTaskKey(item.text)}`);
      if (item.checked) completed += 1;
    }
  }
  identities.sort();
  return {
    schema: 1,
    total: identities.length,
    completed,
    fingerprint: crypto.createHash('sha256').update(JSON.stringify(identities)).digest('hex'),
  };
}

/**
 * Strip trailing line/anchor references from a scope path pattern
 * (e.g. `src/foo.py:10-20`, `path:12,30-40`, `path#L12-L20`).
 *
 * @param {string} pattern - Raw pattern before normalization.
 * @returns {string} Path-only pattern for scope matching.
 */
function stripScopePatternLineReference(pattern) {
  let p = String(pattern || '').trim();
  p = p.replace(/#L\d+(?:-L?\d+)?$/i, '');
  p = p.replace(/:\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*$/, '');
  return p;
}

/**
 * Extract file-path glob patterns from the scope section text.
 * Looks for patterns like `runtime/**`, `src/foo.py`, or backtick-quoted paths.
 * Returns an array of pattern strings suitable for minimatch-style matching.
 *
 * @param {string} scopeText - The raw scope section content.
 * @returns {string[]} Extracted file patterns.
 */
function extractScopePatterns(scopeText) {
  const text = String(scopeText || '');
  if (!text.trim()) return [];

  const patterns = new Set();

  const addPattern = (raw) => {
    const cleaned = stripScopePatternLineReference(raw);
    if (!cleaned) return;
    patterns.add(cleaned);
  };

  // Match backtick-quoted paths (e.g., `runtime/**`, `src/foo.py`)
  const backtickPaths = text.match(/`([^`]+\.[a-z*]+[^`]*)`|`([^`]*\/[^`]+)`/gi) || [];
  backtickPaths.forEach(p => {
    const cleaned = p.replace(/`/g, '').trim();
    if (cleaned && (cleaned.includes('/') || cleaned.includes('*') || cleaned.includes('.'))) {
      addPattern(cleaned);
    }
  });

  // Match bare glob patterns (e.g., runtime/**, tests/*.py)
  const globPatterns = text.match(/(?:^|\s)([\w./-]+\*\*?[\w./*-]*)(?:\s|$|,)/gm) || [];
  globPatterns.forEach(p => {
    const cleaned = p.trim().replace(/,+$/, '');
    if (cleaned) addPattern(cleaned);
  });

  // Match explicit file paths with extensions (e.g., src/main.py, config.yml)
  const filePaths = text.match(/(?:^|\s)([\w][\w./-]*\.(?:py|js|ts|yml|yaml|json|md|txt|cfg|toml|ini))(?:\s|$|,|`)/gm) || [];
  filePaths.forEach(p => {
    const cleaned = p.trim().replace(/,+$/, '').replace(/`/g, '');
    if (cleaned && cleaned.includes('/')) addPattern(cleaned);
  });

  return Array.from(patterns);
}

/**
 * Check whether a file path matches any of the scope patterns.
 * Uses simple glob matching: `**` matches any path segment,
 * `*` matches within a single path segment.
 *
 * @param {string} filePath - The file path to check.
 * @param {string[]} patterns - Scope patterns to match against.
 * @returns {boolean} True if the file matches at least one pattern.
 */
function fileMatchesScopePattern(filePath, patterns) {
  if (!patterns || patterns.length === 0) return true; // No patterns = no restriction
  const fp = String(filePath || '').toLowerCase();

  for (const pattern of patterns) {
    const p = String(pattern || '').toLowerCase();

    // Direct prefix match (e.g., "runtime/" matches "runtime/foo.py")
    if (p.endsWith('/') && fp.startsWith(p)) return true;
    if (p.endsWith('/**') && fp.startsWith(p.slice(0, -3) + '/')) return true;
    if (p.endsWith('/*') && fp.startsWith(p.slice(0, -2) + '/') && !fp.slice(p.length - 1).includes('/')) return true;

    // Exact match
    if (fp === p) return true;

    // Simple glob: convert to regex
    const escaped = p.replace(/[.+^${}()|[\]\\]/g, '\\$&')
      .replace(/\*\*/g, '<<DOUBLESTAR>>')
      .replace(/\*/g, '[^/]*')
      .replace(/<<DOUBLESTAR>>/g, '.*');
    const regex = new RegExp(`^${escaped}$`);
    if (regex.test(fp)) return true;
  }

  return false;
}

/**
 * Validate PR files against scope patterns.
 * Returns an object with scope compliance details.
 *
 * @param {string[]} filesChanged - List of changed file paths.
 * @param {string[]} scopePatterns - Extracted scope patterns.
 * @returns {{ compliant: boolean, inScope: string[], outOfScope: string[], patterns: string[] }}
 */
function validateScopeCompliance(filesChanged, scopePatterns) {
  if (!scopePatterns || scopePatterns.length === 0) {
    // No scope patterns defined — everything is compliant
    return { compliant: true, inScope: filesChanged, outOfScope: [], patterns: [] };
  }

  const inScope = [];
  const outOfScope = [];

  for (const file of filesChanged) {
    if (fileMatchesScopePattern(file, scopePatterns)) {
      inScope.push(file);
    } else {
      outOfScope.push(file);
    }
  }

  return {
    compliant: outOfScope.length === 0,
    inScope,
    outOfScope,
    patterns: scopePatterns,
  };
}

/**
 * When deterministic gates canonicalise acceptance criteria, surface that wording
 * in the agent appendix instead of legacy PR prose that yields zero extractable gates.
 */
function mergeCanonicalAcceptanceSections(sections, deterministicGates) {
  if (!sections || !deterministicGates?.markdown) return sections;
  const gated = parseKeepaliveChecklistSections(deterministicGates.markdown);
  if (!gated?.acceptance) return sections;
  return { ...sections, acceptance: gated.acceptance };
}

/**
 * Surface canonical pytest acceptance in the agent appendix when the PR still
 * uses legacy prose and deterministic gates are not active (for example Cursor
 * dispatches before the pre-agent gate runner).
 */
async function resolveAppendixAcceptanceSections(normalisedSections, deterministicGates, pr) {
  const merged = mergeCanonicalAcceptanceSections(normalisedSections, deterministicGates);
  const issueNumber = extractIssueNumberFromPull(pr);
  if (!issueNumber || !merged?.acceptance) return merged;
  if (!fs.existsSync(ACCEPTANCE_GATE_SCRIPT)) return merged;
  const resolved = await resolveAcceptanceMarkdown(
    `### Acceptance Criteria\n${merged.acceptance}`,
    issueNumber,
  );
  const gated = parseKeepaliveChecklistSections(resolved);
  if (gated?.acceptance) {
    return { ...merged, acceptance: gated.acceptance };
  }
  return merged;
}

/**
 * Build the task appendix that gets passed to the agent prompt.
 * This provides explicit, structured tasks and acceptance criteria.
 * @param {object} sections - Parsed scope/tasks/acceptance sections
 * @param {object} checkboxCounts - { total, checked, unchecked }
 * @param {object} [state] - Optional keepalive state for reconciliation info
 * @param {object} [options] - Additional options
 * @param {string} [options.prBody] - Full PR body to extract Source section from
 */
function buildTaskAppendix(sections, checkboxCounts, state = {}, options = {}) {
  const lines = [];

  lines.push('---');
  lines.push('## PR Tasks and Acceptance Criteria');
  lines.push('');
  lines.push(`**Progress:** ${checkboxCounts.checked}/${checkboxCounts.total} tasks complete, ${checkboxCounts.unchecked} remaining`);
  lines.push('');

  const iteration = toNumber(state.iteration, 0);
  const roundsWithoutTaskCompletion = toNumber(state.rounds_without_task_completion, 0);
  const lastFilesChanged = toNumber(state.last_files_changed, 0);
  const consecutiveZeroActivityRounds = toNumber(state.consecutive_zero_activity_rounds, 0);
  if (
    iteration > 0 ||
    roundsWithoutTaskCompletion > 0 ||
    lastFilesChanged > 0 ||
    consecutiveZeroActivityRounds > 0
  ) {
    lines.push('### Keepalive round facts');
    lines.push('');
    if (iteration > 0) {
      lines.push(`- Keepalive iteration completed: ${iteration}`);
    }
    lines.push(`- Rounds without ticking a task: ${roundsWithoutTaskCompletion}`);
    if (lastFilesChanged > 0) {
      lines.push(`- Files changed in the last agent round: ${lastFilesChanged}`);
    }
    if (consecutiveZeroActivityRounds > 0) {
      lines.push(`- Consecutive zero-activity rounds: ${consecutiveZeroActivityRounds}`);
    }
    lines.push('');
  }

  // Add reconciliation reminder if the previous iteration made changes but didn't check off tasks
  if (state.needs_task_reconciliation) {
    lines.push('### ⚠️ IMPORTANT: Task Reconciliation Required');
    lines.push('');
    lines.push(`The previous iteration changed **${state.last_files_changed || 'some'} file(s)** but did not update task checkboxes.`);
    lines.push('');
    lines.push('**Before continuing, you MUST:**');
    lines.push('1. Review the recent commits to understand what was changed');
    lines.push('2. Determine which task checkboxes should be marked complete');
    lines.push('3. Update the PR body to check off completed tasks');
    lines.push('4. Then continue with remaining tasks');
    lines.push('');
    lines.push('_Failure to update checkboxes means progress is not being tracked properly._');
    lines.push('');
  }

  if (sections?.scope) {
    lines.push('### Scope');
    lines.push(sections.scope);
    lines.push('');
  }

  if (sections?.tasks) {
    lines.push('### Tasks');
    lines.push('Complete these in order. Mark checkbox done ONLY after implementation is verified:');
    lines.push('');
    lines.push(sections.tasks);
    lines.push('');
  }

  if (sections?.acceptance) {
    lines.push('### Acceptance Criteria');
    lines.push('The PR is complete when ALL of these are satisfied:');
    lines.push('');
    lines.push(sections.acceptance);
    lines.push('');
  }

  const attemptedTasks = normaliseAttemptedTasks(state?.attempted_tasks);
  const candidateSource = sections?.tasks || sections?.acceptance || '';
  const taskItems = extractChecklistItems(candidateSource).filter((item) =>
    isActionableChecklistItemText(item.text)
  );
  const unchecked = taskItems.filter((item) => !item.checked);
  const attemptedKeys = new Set(attemptedTasks.map((entry) => entry.key));
  const suggested = unchecked.find((item) => !attemptedKeys.has(normaliseTaskKey(item.text))) || unchecked[0];

  if (attemptedTasks.length > 0) {
    lines.push('### Recently Attempted Tasks');
    lines.push('Avoid repeating these unless a task needs explicit follow-up:');
    lines.push('');
    attemptedTasks.slice(-3).forEach((entry) => {
      lines.push(`- ${entry.task}`);
    });
    lines.push('');
  }

  if (suggested?.text) {
    lines.push('### Suggested Next Task');
    lines.push(`- ${suggested.text}`);
    lines.push('');
  }

  // Add Source section if PR body contains links to parent issues/PRs
  if (options.prBody) {
    const sourceSection = extractSourceSection(options.prBody);
    if (sourceSection) {
      lines.push('### Source Context');
      lines.push('_For additional background, check these linked issues/PRs:_');
      lines.push('');
      lines.push(sourceSection);
      lines.push('');
    }
  }

  lines.push('---');

  return lines.join('\n');
}

async function fetchPrBody({ github, context, prNumber, core }) {
  if (!github?.rest?.pulls?.get || !context?.repo?.owner || !context?.repo?.repo) {
    return '';
  }
  try {
    const pr = await fetchPullRequestCached({ github, context, prNumber, core });
    return String(pr?.body || '');
  } catch (error) {
    if (core) {
      core.info(`Failed to fetch PR body for task focus: ${error.message}`);
    }
    return '';
  }
}

function extractConfigSnippet(body) {
  const source = String(body || '');
  if (!source.trim()) {
    return '';
  }

  // API contract: all naming variants exist in production PR bodies
  const commentBlockPatterns = [
    /<!--\s*agent-config:start\s*-->([\s\S]*?)<!--\s*agent-config:end\s*-->/i,
    /<!--\s*keepalive-config:start\s*-->([\s\S]*?)<!--\s*keepalive-config:end\s*-->/i,
    /<!--\s*codex-config:start\s*-->([\s\S]*?)<!--\s*codex-config:end\s*-->/i,
    /<!--\s*keepalive-config:\s*({[\s\S]*?})\s*-->/i,
  ];
  for (const pattern of commentBlockPatterns) {
    const match = source.match(pattern);
    if (match && match[1]) {
      return match[1].trim();
    }
  }

  const headingBlock = source.match(
    /(#+\s*(?:Keepalive|Codex)\s+config[^\n]*?)\n+```[a-zA-Z0-9_-]*\n([\s\S]*?)```/i
  );
  if (headingBlock && headingBlock[2]) {
    return headingBlock[2].trim();
  }

  return '';
}

function parseConfigFromSnippet(snippet) {
  const trimmed = normalise(snippet);
  if (!trimmed) {
    return {};
  }

  try {
    const parsed = JSON.parse(trimmed);
    if (parsed && typeof parsed === 'object') {
      return parsed;
    }
  } catch (error) {
    // fall back to key/value parsing
  }

  const result = {};
  const lines = trimmed.split(/\r?\n/);
  for (const line of lines) {
    const candidate = line.trim();
    if (!candidate || candidate.startsWith('#')) {
      continue;
    }
    const match = candidate.match(/^([^:=\s]+)\s*[:=]\s*(.+)$/);
    if (!match) {
      continue;
    }
    const key = match[1].trim();
    const rawValue = match[2].trim();
    const cleanedValue = rawValue.replace(/\s+#.*$/, '').replace(/\s+\/\/.*$/, '').trim();
    if (!key) {
      continue;
    }
    const lowered = cleanedValue.toLowerCase();
    if (['true', 'false', 'yes', 'no', 'on', 'off'].includes(lowered)) {
      result[key] = ['true', 'yes', 'on'].includes(lowered);
    } else if (!Number.isNaN(Number(cleanedValue))) {
      result[key] = Number(cleanedValue);
    } else {
      result[key] = cleanedValue;
    }
  }

  return result;
}

function normaliseConfig(config = {}) {
  const cfg = config && typeof config === 'object' ? config : {};
  const trace = normalise(cfg.trace || cfg.keepalive_trace);
  const promptMode = normalise(cfg.prompt_mode ?? cfg.promptMode);
  const promptFile = normalise(cfg.prompt_file ?? cfg.promptFile);
  const promptScenario = normalise(cfg.prompt_scenario ?? cfg.promptScenario);
  const executionProfile = normalise(
    cfg.execution_profile ?? cfg.executionProfile ?? cfg.worker_profile ?? cfg.workerProfile,
  );
  return {
    keepalive_enabled: toBool(
      cfg.keepalive_enabled ?? cfg.enable_keepalive ?? cfg.keepalive,
      true
    ),
    autofix_enabled: toBool(cfg.autofix_enabled ?? cfg.autofix, false),
    iteration: toNumber(cfg.iteration ?? cfg.keepalive_iteration, 0),
    max_iterations: cfg.max_iterations ?? cfg.keepalive_max_iterations,
    failure_threshold: toNumber(cfg.failure_threshold ?? cfg.keepalive_failure_threshold, 3),
    trace,
    prompt_mode: promptMode,
    prompt_file: promptFile,
    prompt_scenario: promptScenario,
    execution_profile: executionProfile,
    verifier_agent: normalise(cfg.verifier_agent),
    progress_review_threshold: cfg.progress_review_threshold != null ? toNumber(cfg.progress_review_threshold, 4) : undefined,
    complete_gate_failure_rounds: cfg.complete_gate_failure_rounds != null ? toNumber(cfg.complete_gate_failure_rounds, 3) : undefined,
  };
}

function parseConfig(body) {
  const snippet = extractConfigSnippet(body);
  const parsed = parseConfigFromSnippet(snippet);
  return normaliseConfig(parsed);
}

function formatProgressBar(current, total, width = 10) {
  if (!Number.isFinite(total) || total <= 0) {
    return 'n/a';
  }
  const safeWidth = Number.isFinite(width) && width > 0 ? Math.floor(width) : 10;
  const bounded = Math.max(0, Math.min(current, total));
  const filled = Math.round((bounded / total) * safeWidth);
  const empty = Math.max(0, safeWidth - filled);
  return `[${'#'.repeat(filled)}${'-'.repeat(empty)}] ${bounded}/${total}`;
}

async function resolvePrNumber({ github, context, core, payload: overridePayload }) {
  const payload = overridePayload || context.payload || {};
  const eventName = context.eventName;

  // Support explicit PR number from override payload (for workflow_dispatch)
  if (overridePayload?.workflow_run?.pull_requests?.[0]?.number) {
    return overridePayload.workflow_run.pull_requests[0].number;
  }

  if (
    (eventName === 'pull_request' || eventName === 'pull_request_target')
    && payload.pull_request
  ) {
    return payload.pull_request.number;
  }

  if (eventName === 'workflow_run' && payload.workflow_run) {
    const pr = Array.isArray(payload.workflow_run.pull_requests)
      ? payload.workflow_run.pull_requests[0]
      : null;
    if (pr && pr.number) {
      return pr.number;
    }
    const headSha = payload.workflow_run.head_sha;
    if (headSha && github?.rest?.repos?.listPullRequestsAssociatedWithCommit) {
      try {
        const { data } = await github.rest.repos.listPullRequestsAssociatedWithCommit({
          owner: context.repo.owner,
          repo: context.repo.repo,
          commit_sha: headSha,
        });
        if (Array.isArray(data) && data[0]?.number) {
          return data[0].number;
        }
      } catch (error) {
        if (core) core.info(`Unable to resolve PR from head sha: ${error.message}`);
      }
    }
  }

  return 0;
}

/**
 * Classify gate failure type to determine appropriate fix mode
 * @returns {Object} { failureType: 'test'|'mypy'|'lint'|'none'|'unknown', shouldFixMode: boolean, failedJobs: string[] }
 */
async function classifyGateFailure({ github, context, pr, core }) {
  if (!pr) {
    return { failureType: 'unknown', shouldFixMode: false, failedJobs: [] };
  }

  try {
    // Get the latest Gate workflow run
    const { data } = await github.rest.actions.listWorkflowRuns({
      owner: context.repo.owner,
      repo: context.repo.repo,
      workflow_id: 'pr-00-gate.yml',
      branch: pr.head.ref,
      event: 'pull_request',
      per_page: 5,
    });

    const run = data?.workflow_runs?.find((r) => r.head_sha === pr.head.sha);
    if (!run || run.conclusion === 'success') {
      return { failureType: 'none', shouldFixMode: false, failedJobs: [] };
    }

    // Get jobs for this run to identify what failed
    const { data: jobsData } = await github.rest.actions.listJobsForWorkflowRun({
      owner: context.repo.owner,
      repo: context.repo.repo,
      run_id: run.id,
    });

    const failedJobs = (jobsData?.jobs || [])
      .filter((job) => job.conclusion === 'failure')
      .map((job) => job.name.toLowerCase());

    if (failedJobs.length === 0) {
      return { failureType: 'unknown', shouldFixMode: false, failedJobs: [] };
    }

    // Classify failure type based on job names
    const hasTestFailure = failedJobs.some((name) =>
      name.includes('test') || name.includes('pytest') || name.includes('unittest')
    );
    const hasMypyFailure = failedJobs.some((name) =>
      name.includes('mypy') || name.includes('type') || name.includes('typecheck')
    );
    const hasLintFailure = failedJobs.some((name) =>
      name.includes('lint') || name.includes('ruff') || name.includes('black') || name.includes('format')
    );

    // Determine primary failure type (prioritize test > mypy > lint)
    let failureType = 'unknown';
    if (hasTestFailure) {
      failureType = 'test';
    } else if (hasMypyFailure) {
      failureType = 'mypy';
    } else if (hasLintFailure) {
      failureType = 'lint';
    }

    // Route all classifiable failures to fix mode so the keepalive loop
    // can dispatch a CI-fix iteration.  Previously lint was excluded on
    // the assumption that a separate autofix chain would handle it, but
    // that chain is fragile (depends on repository_dispatch + dispatcher
    // + autofix-loop) and has broken in practice, leaving PRs stalled
    // when lint is the only gate failure.
    const shouldFixMode = failureType === 'test' || failureType === 'mypy' || failureType === 'lint' || failureType === 'unknown';

    if (core) {
      core.info(`[keepalive] Gate failure classification: type=${failureType}, shouldFixMode=${shouldFixMode}, failedJobs=[${failedJobs.join(', ')}]`);
    }

    return { failureType, shouldFixMode, failedJobs };
  } catch (error) {
    if (core) core.info(`Failed to classify gate failure: ${error.message}`);
    return { failureType: 'unknown', shouldFixMode: true, failedJobs: [] };
  }
}


async function resolveGateConclusion({ github, context, pr, eventName, payload, core }) {
  const run = await resolveGateRun({ github, context, pr, eventName, payload, core });
  return run.conclusion;
}

async function resolveGateRun({ github, context, pr, eventName, payload, core }) {
  if (eventName === 'workflow_run') {
    const run = payload?.workflow_run;
    const runId = Number(run?.id) || 0;
    const runHeadSha = normalise(run?.head_sha);
    const prHeadSha = normalise(pr?.head?.sha);
    if (!runHeadSha || !prHeadSha || runHeadSha !== prHeadSha) {
      if (core?.info) {
        core.info(
          `[keepalive] Gate run ${runId} is for commit ${runHeadSha || 'unknown'}, not PR head ${prHeadSha || 'unknown'}; treating Gate as pending.`,
        );
      }
      return { conclusion: '', runId: 0 };
    }
    return {
      conclusion: normalise(run?.conclusion),
      runId,
    };
  }

  if (!pr) {
    return { conclusion: '', runId: 0 };
  }

  try {
    const { data } = await github.rest.actions.listWorkflowRuns({
      owner: context.repo.owner,
      repo: context.repo.repo,
      workflow_id: 'pr-00-gate.yml',
      branch: pr.head.ref,
      event: 'pull_request',
      per_page: 20,
    });
    if (Array.isArray(data?.workflow_runs)) {
      const match = data.workflow_runs.find((run) => run.head_sha === pr.head.sha);
      if (match) {
        return {
          conclusion: normalise(match.conclusion),
          runId: Number(match.id) || 0,
        };
      }
      const latest = data.workflow_runs[0];
      if (latest) {
        if (core?.info) {
          core.info(
            `[keepalive] Gate run ${Number(latest.id) || 0} is for commit ${latest.head_sha || 'unknown'}, not PR head ${pr.head.sha || 'unknown'}; treating Gate as pending.`,
          );
        }
        return { conclusion: '', runId: 0 };
      }
    }
  } catch (error) {
    if (core) core.info(`Failed to resolve Gate conclusion: ${error.message}`);
  }

  return { conclusion: '', runId: 0 };
}

function extractCheckRunId(job) {
  const directId = Number(job?.check_run_id);
  if (Number.isFinite(directId) && directId > 0) {
    return directId;
  }
  const url = normalise(job?.check_run_url ?? job?.check_run?.url);
  const match = url.match(/\/check-runs\/(\d+)/i);
  if (match) {
    return Number(match[1]) || 0;
  }
  return 0;
}

const RATE_LIMIT_PATTERNS = [
  /rate limit/i,
  /rate[-\s]limit/i,
  /rate[-\s]limited/i,
  /secondary rate limit/i,
  /abuse detection/i,
  /too many requests/i,
  /api rate/i,
  /exceeded.*rate limit/i,
];

function hasRateLimitSignal(text) {
  const candidate = normalise(text);
  if (!candidate) {
    return false;
  }
  return RATE_LIMIT_PATTERNS.some((pattern) => pattern.test(candidate));
}

function defaultKeepaliveRetryWorkflowId() {
  return process.env.GITHUB_WORKFLOW === 'Agents Gate Followups'
    ? 'agents-81-gate-followups.yml'
    : 'agents-keepalive-loop.yml';
}

function normaliseKeepaliveTopology(retryWorkflowId) {
  const id = normalise(retryWorkflowId);
  return id === 'agents-keepalive-loop.yml' ? 'root' : 'consumer';
}

function consumerLabelWakeupSupported(options = {}) {
  if (typeof options.labelWakeupSupported === 'boolean') {
    return options.labelWakeupSupported;
  }
  return process.env.USE_CONSOLIDATED_WORKFLOWS === 'true';
}

/**
 * Build operator-facing recovery copy for a keepalive topology.
 * @param {'root'|'consumer'} topology
 * @param {{ labelWakeupSupported?: boolean }} [options]
 */
function buildKeepaliveRecoveryText(topology, options = {}) {
  const resolved = topology === 'root' ? 'root' : 'consumer';
  const dispatchWorkflow = resolved === 'root'
    ? 'agents-keepalive-loop.yml'
    : 'agents-81-gate-followups.yml';
  const labelStep = 'Add the `agent:retry` label to this PR';
  const dispatchRetryStep = `Dispatch \`${dispatchWorkflow}\` with \`force_retry=true\``;
  const labelWakeupSupported = resolved === 'root' || consumerLabelWakeupSupported(options);
  const immediateRetryStep = resolved === 'root' || labelWakeupSupported
    ? `${labelStep} (or ${dispatchRetryStep})`
    : dispatchRetryStep;
  const immediateRetryBullet = `- ${immediateRetryStep}`;
  const immediateRetryShort = `- ${labelStep}`;
  const consumerRetryBullet = immediateRetryBullet;
  const pauseClearEvents = labelWakeupSupported
    ? `\`agent:retry\` (or \`workflow_dispatch\` of \`${dispatchWorkflow}\` with \`force_retry=true\`), ` +
        'the issued recovery lease (retried by the hourly sweep if deferred), a new PR head commit, or an execution agent change'
    : `\`workflow_dispatch\` of \`${dispatchWorkflow}\` with \`force_retry=true\`, ` +
        'the issued recovery lease (retried by the hourly sweep if deferred), a new PR head commit, or an execution agent change';
  const retryTriggerNoun = resolved === 'root'
    ? 'keepalive loop'
    : 'Gate followups keepalive evaluation';
  const rateLimitRestartStep2 = resolved === 'root'
    ? (
      `2. **Add** the \`agent:retry\` label to this PR\n` +
      `   - This will trigger the ${retryTriggerNoun} to retry\n` +
      '   - The `agent:rate-limited` label will be automatically removed'
    )
    : (
      `2. **Retry** via ${dispatchRetryStep}\n` +
      `   - This will trigger the ${retryTriggerNoun} to retry\n` +
      (labelWakeupSupported
        ? '   - Consolidated repos (`USE_CONSOLIDATED_WORKFLOWS==\'true\'`) may also use the `agent:retry` label when `agents:keepalive` is present\n'
        : '')
      + '   - The `agent:rate-limited` label will be automatically removed'
    );
  const skippedLeadLine = resolved === 'consumer'
    ? `${consumerRetryBullet}, OR`
    : `${immediateRetryShort}, OR`;
  const cancelledLeadLine = resolved === 'consumer' ? consumerRetryBullet : immediateRetryShort;
  return {
    immediateRetryBullet,
    immediateRetryShort,
    skippedRetryLines: [
      '**To retry:**',
      skippedLeadLine,
      '- Wait for conditions to resolve (e.g., Gate success, labels present)',
    ],
    cancelledRetryLines: [
      '**To retry:**',
      cancelledLeadLine,
    ],
    pauseClearEvents,
    rateLimitRestartStep2,
    deferImmediateRetry: `**To retry immediately:** ${immediateRetryStep}`,
    dispatchWorkflow,
    labelWakeupSupported,
  };
}

// Comment marker for rate limit notifications to prevent spam
const RATE_LIMIT_COMMENT_MARKER = '<!-- rate-limit-notification -->';
// Minimum time between rate limit notifications (1 hour in ms)
const RATE_LIMIT_NOTIFICATION_COOLDOWN_MS = 60 * 60 * 1000;

/**
 * Check if a rate limit notification was recently posted to avoid spam.
 * Looks for comments with the rate limit marker within the cooldown period.
 */
async function hasRecentRateLimitNotification({ github: rawGithub, context, prNumber, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, task: KEEPALIVE_TASK });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  try {
    // listComments returns oldest-first and ignores sort/direction, so bound the
    // read with `since`: only comments updated within the cooldown window can
    // satisfy the created_at check below, regardless of how long the PR thread is.
    const now = Date.now();
    const listParams = {
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: prNumber,
      per_page: 100,
      since: new Date(now - RATE_LIMIT_NOTIFICATION_COOLDOWN_MS).toISOString(),
    };
    const comments =
      typeof github.paginate === 'function'
        ? await github.paginate(github.rest.issues.listComments, listParams)
        : (await github.rest.issues.listComments(listParams)).data || [];

    for (let i = comments.length - 1; i >= 0; i--) {
      const comment = comments[i];
      if (comment.body && comment.body.includes(RATE_LIMIT_COMMENT_MARKER)) {
        const commentTime = new Date(comment.created_at).getTime();
        if (now - commentTime < RATE_LIMIT_NOTIFICATION_COOLDOWN_MS) {
          if (core) core.info(`Recent rate limit notification found (${Math.round((now - commentTime) / 60000)}m ago), skipping duplicate`);
          return true;
        }
      }
    }
    return false;
  } catch (error) {
    // If we can't check comments, assume no recent notification to be safe
    if (core) core.debug(`Failed to check for recent rate limit notifications: ${error.message}`);
    return false;
  }
}

/**
 * Post a rate limit notification to a PR and add the agent:rate-limited label.
 * This is called when rate limits prevent the agent from working.
 *
 * @param {Object} options
 * @param {Object} options.github - GitHub API client (should use a different token pool if possible)
 * @param {Object} options.context - GitHub Actions context
 * @param {Object} options.core - GitHub Actions core
 * @param {number} options.prNumber - PR number
 * @param {string} options.errorMessage - The rate limit error message
 * @param {string} options.resetTime - When the rate limit resets (ISO string)
 * @param {number} options.remaining - Remaining API calls
 * @param {string} options.action - The action that was being performed
 * @param {string} options.reason - The reason for the action
 * @returns {Object} { posted: boolean, labeled: boolean, skipped: boolean, error: string|null }
 */
async function postRateLimitNotification({
  github: rawGithub,
  context,
  core,
  prNumber,
  errorMessage,
  resetTime,
  remaining,
  action,
  reason,
  retryWorkflowId,
}) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, task: KEEPALIVE_TASK });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const topology = normaliseKeepaliveTopology(
    retryWorkflowId || defaultKeepaliveRetryWorkflowId(),
  );
  const recoveryText = buildKeepaliveRecoveryText(topology);

  const result = { posted: false, labeled: false, skipped: false, error: null };

  if (!prNumber || !github?.rest?.issues) {
    result.error = 'Missing required parameters';
    return result;
  }

  try {
    // Check for recent notification to avoid spam
    const hasRecent = await hasRecentRateLimitNotification({ github, context, prNumber, core });
    if (hasRecent) {
      result.skipped = true;
      if (core) core.info('Skipping rate limit notification - recent notification exists');
      return result;
    }
  } catch (error) {
    // Continue even if check fails - better to potentially duplicate than to miss notification
    if (core) core.debug(`Rate limit notification check failed: ${error.message}`);
  }

  // Build the notification comment
  const resetTimeFormatted = resetTime || 'unknown';
  const commentBody = `${RATE_LIMIT_COMMENT_MARKER}
## ⚠️ Agent Paused - Rate Limit Reached

The keepalive loop has been **paused** because GitHub API rate limits have been exceeded.

| Field | Value |
|-------|-------|
| PR | #${prNumber} |
| Action | ${action || 'unknown'} |
| Reason | ${reason || 'rate-limit'} |
| Rate Limit Remaining | ${remaining ?? 'unknown'} |
| Rate Limit Reset | ${resetTimeFormatted} |
| Error | ${errorMessage || 'API rate limit exceeded'} |

### What this means
- The agent cannot make progress until rate limits reset
- The PR status comment may show as "running" but no work is being done
- This notification will not repeat for at least 1 hour

### To restart the agent
1. **Wait** for the rate limit to reset (see time above)
${recoveryText.rateLimitRestartStep2}

_If this happens frequently, consider adjusting workflow concurrency or rate limit capacity._
`;

  // Try to post the comment
  try {
    await github.rest.issues.createComment({
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: prNumber,
      body: commentBody,
    });
    result.posted = true;
    if (core) core.info(`Posted rate limit notification to PR #${prNumber}`);
  } catch (error) {
    result.error = `Failed to post comment: ${error.message}`;
    if (core) core.warning(result.error);
  }

  // Try to add the label
  try {
    await github.rest.issues.addLabels({
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: prNumber,
      labels: ['agent:rate-limited'],
    });
    result.labeled = true;
    if (core) core.info(`Added agent:rate-limited label to PR #${prNumber}`);
  } catch (error) {
    // Don't overwrite previous error
    const labelError = `Failed to add label: ${error.message}`;
    if (core) core.warning(labelError);
    if (!result.error) {
      result.error = labelError;
    }
  }

  return result;
}

function annotationsContainRateLimit(annotations = []) {
  for (const annotation of annotations) {
    const combined = [
      annotation?.message,
      annotation?.title,
      annotation?.raw_details,
    ]
      .filter(Boolean)
      .join(' ');
    if (hasRateLimitSignal(combined)) {
      return true;
    }
  }
  return false;
}

function extractRateLimitLogText(data) {
  if (!data) {
    return '';
  }
  const buffer = Buffer.isBuffer(data) ? data : Buffer.from(data);
  if (buffer.length >= 2 && buffer[0] === 0x1f && buffer[1] === 0x8b) {
    try {
      const zlib = require('zlib');
      return zlib.gunzipSync(buffer).toString('utf8');
    } catch (error) {
      return buffer.toString('utf8');
    }
  }
  return buffer.toString('utf8');
}

function logContainsRateLimit(data) {
  const text = extractRateLimitLogText(data);
  if (!text) {
    return false;
  }
  const sample = text.length > 500000 ? `${text.slice(0, 250000)}\n${text.slice(-250000)}` : text;

  const lines = sample.split('\n');
  // Pattern to identify error lines: ##[error] or HTTP 403/429 or status 403/429 or plain-text Error:
  const errorIndicatorPattern = /##\[error\]|HTTP(?:\/\d(?:\.\d)?)?\s*[:=]?\s*(?:403|429)\b|status\s*[:=]?\s*(?:403|429)\b|\bError:/i;

  for (const line of lines) {
    const normalisedLine = normalise(line);
    if (errorIndicatorPattern.test(normalisedLine) && hasRateLimitSignal(normalisedLine)) {
      return true;
    }
  }
  return false;
}

async function detectRateLimitCancellation({ github, context, runId, core }) {
  const targetRunId = Number(runId) || 0;
  if (!targetRunId || !github?.rest?.actions?.listJobsForWorkflowRun) {
    return false;
  }
  const canCheckAnnotations = Boolean(github?.rest?.checks?.listAnnotations);
  const canCheckLogs = Boolean(github?.rest?.actions?.downloadJobLogsForWorkflowRun);
  if (!canCheckAnnotations && !canCheckLogs) {
    if (core) core.info('Rate limit detection skipped; no annotations or logs API available.');
    return false;
  }

  try {
    const { data } = await github.rest.actions.listJobsForWorkflowRun({
      owner: context.repo.owner,
      repo: context.repo.repo,
      run_id: targetRunId,
      per_page: 100,
    });
    const jobs = Array.isArray(data?.jobs) ? data.jobs : [];
    for (const job of jobs) {
      // Skip jobs that never ran — they have no logs to download and
      // querying them returns 404 ("Not Found"), producing noisy warnings.
      const jobStatusRaw = job?.status;
      const jobConclusionRaw = job?.conclusion;
      const jobStatus = String(jobStatusRaw || '').toLowerCase();
      const jobConclusion = String(jobConclusionRaw || '').toLowerCase();
      const hasStatus = typeof jobStatusRaw === 'string' && jobStatusRaw.trim() !== '';
      const hasConclusion = typeof jobConclusionRaw === 'string' && jobConclusionRaw.trim() !== '';
      const jobRan = (!hasStatus && !hasConclusion) ||
        (jobStatus === 'completed' && jobConclusion !== 'skipped');

      if (canCheckAnnotations) {
        const checkRunId = extractCheckRunId(job);
        if (checkRunId) {
          const params = {
            owner: context.repo.owner,
            repo: context.repo.repo,
            check_run_id: checkRunId,
            per_page: 100,
          };
          const annotations = github.paginate
            ? await github.paginate(github.rest.checks.listAnnotations, params)
            : (await github.rest.checks.listAnnotations(params))?.data;
          if (annotationsContainRateLimit(annotations)) {
            return true;
          }
        }
      }

      if (canCheckLogs) {
        const jobId = Number(job?.id) || 0;
        if (jobId && jobRan) {
          try {
            const logs = await github.rest.actions.downloadJobLogsForWorkflowRun({
              owner: context.repo.owner,
              repo: context.repo.repo,
              job_id: jobId,
            });
            if (logContainsRateLimit(logs?.data)) {
              return true;
            }
          } catch (error) {
            if (core) core.info(`Failed to inspect Gate job logs for rate limits: ${error.message}`);
          }
        }
      }
    }
  } catch (error) {
    if (core) core.info(`Failed to inspect Gate cancellation signals for rate limits: ${error.message}`);
  }

  return false;
}

/**
 * Check API rate limit status before starting operations.
 * Returns summary of available capacity across all tokens.
 *
 * @param {Object} options
 * @param {Object} options.github - GitHub API client
 * @param {Object} options.core - GitHub Actions core
 * @param {number} options.minRequired - Minimum API calls needed (default: 50)
 * @returns {Object} { canProceed, shouldDefer, totalRemaining, totalLimit, tokens, recommendation }
 */
async function checkRateLimitStatus({ github: rawGithub, core, minRequired = 50 }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, task: KEEPALIVE_TASK });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  // First check the current token's rate limit (always available)
  let primaryRemaining = 5000;
  let primaryLimit = 5000;
  let primaryReset = null;

  try {
    if (github?.rest?.rateLimit?.get) {
      const { data } = await github.rest.rateLimit.get();
      primaryRemaining = data.resources.core.remaining;
      primaryLimit = data.resources.core.limit;
      primaryReset = data.resources.core.reset * 1000;
    }
  } catch (error) {
    core?.warning?.(`Failed to check primary rate limit: ${error.message}`);
  }

  const primaryPercentUsed = primaryLimit > 0
    ? ((primaryLimit - primaryRemaining) / primaryLimit * 100).toFixed(1)
    : 0;

  const result = {
    primary: {
      remaining: primaryRemaining,
      limit: primaryLimit,
      percentUsed: parseFloat(primaryPercentUsed),
      reset: primaryReset ? new Date(primaryReset).toISOString() : null,
    },
    tokens: [],
    totalRemaining: primaryRemaining,
    totalLimit: primaryLimit,
    canProceed: primaryRemaining >= minRequired,
    shouldDefer: false,
    recommendation: 'proceed',
  };

  // If load balancer is available AND initialized, check all tokens
  if (tokenLoadBalancer?.isInitialized?.()) {
    try {
      const summary = tokenLoadBalancer.getRegistrySummary();
      result.tokens = summary;

      // Calculate totals across all token pools
      let totalRemaining = 0;
      let totalLimit = 0;
      let healthyCount = 0;
      let criticalCount = 0;

      for (const token of summary) {
        const remaining = typeof token.rateLimit?.remaining === 'number'
          ? token.rateLimit.remaining
          : 0;
        const limit = typeof token.rateLimit?.limit === 'number'
          ? token.rateLimit.limit
          : 5000;

        totalRemaining += remaining;
        totalLimit += limit;

        if (token.status === 'healthy' || token.status === 'moderate') {
          healthyCount++;
        } else if (token.status === 'critical') {
          criticalCount++;
        }
      }

      result.totalRemaining = totalRemaining || primaryRemaining;
      result.totalLimit = totalLimit || primaryLimit;
      result.healthyTokens = healthyCount;
      result.criticalTokens = criticalCount;

      // Determine if we should defer
      result.shouldDefer = tokenLoadBalancer.shouldDefer(minRequired);
      result.canProceed = !result.shouldDefer && result.totalRemaining >= minRequired;

      // Calculate recommendation
      if (result.shouldDefer) {
        const minutesUntilReset = tokenLoadBalancer.getTimeUntilReset();
        result.recommendation = minutesUntilReset
          ? `defer-${minutesUntilReset}m`
          : 'defer-unknown';
      } else if (result.totalRemaining < minRequired * 3) {
        result.recommendation = 'proceed-with-caution';
      } else {
        result.recommendation = 'proceed';
      }
    } catch (error) {
      core?.debug?.(`Load balancer check failed: ${error.message}`);
    }
  } else {
    // Fallback: just use primary token status
    result.shouldDefer = primaryRemaining < minRequired;
    result.canProceed = primaryRemaining >= minRequired;

    if (result.shouldDefer) {
      const minutesUntilReset = primaryReset
        ? Math.max(0, Math.ceil((primaryReset - Date.now()) / 1000 / 60))
        : null;
      result.recommendation = minutesUntilReset
        ? `defer-${minutesUntilReset}m`
        : 'defer-unknown';
    }
  }

  // Log summary
  core?.info?.(`Rate limit status: ${result.totalRemaining}/${result.totalLimit} remaining, ` +
    `can proceed: ${result.canProceed}, recommendation: ${result.recommendation}`);

  return result;
}

function resolveAgentRunFailurePause({
  failure = {},
  failureThreshold,
  forceRetry = false,
  headSha = '',
  previousHeadSha = '',
  agentType = '',
  previousAgent = '',
  recoveryLease = {},
  action = '',
  forcedLeaseDeferred = false,
} = {}) {
  const stored = failure && typeof failure === 'object' ? failure : {};
  const reason = normalise(stored.reason);
  const count = toNumber(stored.count, 0);
  const threshold = Math.max(1, toNumber(failureThreshold, 3));
  const isAgentRunFailure = reason === 'agent-run-failed' && count > 0;
  const reachedThreshold = isAgentRunFailure && count >= threshold;
  const failureHeadSha = normalise(stored.head_sha) || normalise(previousHeadSha);
  const failureAgent = normalise(stored.agent) || normalise(previousAgent);
  const head = normalise(headSha);
  const agent = normalise(agentType);
  const lease = recoveryLease && typeof recoveryLease === 'object' ? recoveryLease : {};
  const forcedRetry = toBool(forceRetry, false);
  const forcedRecoveryLease = forcedRetry && lease.status === 'issued';

  const headChanged = Boolean(isAgentRunFailure && failureHeadSha && head && failureHeadSha !== head);
  const agentChanged = Boolean(isAgentRunFailure && failureAgent && agent && failureAgent !== agent);
  const normalizedAction = normalise(action);
  const isExecutionOrReviewAction =
    !normalizedAction || ['run', 'fix', 'review', 'conflict'].includes(normalizedAction);

  const releasesPause = Boolean(
    reachedThreshold && (
      forcedRetry ||
      forcedRecoveryLease ||
      headChanged ||
      agentChanged
    ),
  );
  // Below the failure threshold, automated retries arrive with force_retry=true
  // and must preserve the stored count on the same head and execution agent so
  // persistent failures accumulate to the threshold instead of oscillating.
  // When an issued recovery lease is deferred (e.g. operator guard, skipped
  // runner, or preflight-only failure before the agent starts), keep the
  // threshold pause intact until the lease actually executes or another release
  // occurs.
  const clearsFailureCounter = Boolean(
    isAgentRunFailure && (
      headChanged ||
      agentChanged ||
      (
        reachedThreshold &&
        (forcedRetry || forcedRecoveryLease) &&
        isExecutionOrReviewAction &&
        !forcedLeaseDeferred
      )
    ),
  );
  const atThreshold = reachedThreshold && !releasesPause;

  return {
    atThreshold,
    releasesPause,
    clearsFailureCounter,
    headChanged,
    agentChanged,
    count,
    threshold,
    reason,
  };
}

function agentExecutionStartedForRound(agentExecutionStarted) {
  if (agentExecutionStarted === undefined || agentExecutionStarted === null || agentExecutionStarted === '') {
    return true;
  }
  return toBool(agentExecutionStarted, false);
}

function agentRoundRanForZeroActivity({ action, runResult, agentExecutionStarted }) {
  if (!AGENT_EXECUTION_ACTIONS.has(action) || !runResult) {
    return false;
  }
  if (['skipped', 'cancelled'].includes(runResult)) {
    return false;
  }
  return agentExecutionStartedForRound(agentExecutionStarted);
}

function isDispatchRefusalRound({ action, runResult, agentExecutionStarted }) {
  return (
    ['run', 'fix'].includes(action) &&
    runResult === 'skipped' &&
    agentExecutionStarted === false
  );
}

function evaluateDispatchRefusalStop(state = {}, { headSha = '', agentType = '', now = Date.now() } = {}) {
  const count = toNumber(state.consecutive_dispatch_refusals, 0);
  const threshold = DISPATCH_REFUSAL_ROUND_THRESHOLD;
  const refusalHead = normalise(state.dispatch_refusal_head_sha) || normalise(state.head_sha);
  const refusalAgent = normalise(state.dispatch_refusal_agent) || normalise(state.current_agent);
  const head = normalise(headSha);
  const agent = normalise(agentType);
  const headChanged = Boolean(refusalHead && head && refusalHead !== head);
  const agentChanged = Boolean(refusalAgent && agent && refusalAgent !== agent);
  const lastAt = state.last_dispatch_refusal_at;
  const lastMs = lastAt ? Date.parse(lastAt) : NaN;
  const clearAtMs = Number.isFinite(lastMs) ? lastMs + DISPATCH_REFUSAL_CLEAR_MS : null;
  const timeClears = clearAtMs !== null && now >= clearAtMs;
  const clearAt = clearAtMs !== null ? new Date(clearAtMs).toISOString() : '';
  const stopped = count >= threshold && !headChanged && !agentChanged && !timeClears;
  return {
    count,
    threshold,
    stopped,
    headChanged,
    agentChanged,
    timeClears,
    clearAt,
  };
}

async function summarizeDispatchRefusedStopsForPullRequests({
  github,
  context,
  pullRequests = [],
  core,
} = {}) {
  let stoppedCount = 0;
  let pastClearTimeCount = 0;
  const now = Date.now();
  for (const pr of pullRequests) {
    if (!pr || !pr.number) {
      continue;
    }
    try {
      const { state } = await loadKeepaliveState({
        github,
        context,
        prNumber: pr.number,
      });
      const activeState = state || {};
      const evalResult = evaluateDispatchRefusalStop(activeState, {
        headSha: pr.head?.sha || activeState.head_sha,
        agentType: activeState.current_agent,
        now,
      });
      if (evalResult.stopped) {
        stoppedCount += 1;
      }
      if (evalResult.count >= evalResult.threshold && evalResult.timeClears) {
        pastClearTimeCount += 1;
      }
    } catch (error) {
      core?.debug?.(`Dispatch-refusal sweep skipped PR #${pr.number}: ${error.message}`);
    }
  }
  const text =
    `Dispatch-refused stops: ${stoppedCount}; past clear time: ${pastClearTimeCount}`;
  return { stoppedCount, pastClearTimeCount, text };
}

/**
 * Remove every concrete `agent:<key>` label on a PR except `agent:<keepAgent>`.
 * `agent:auto` and the control labels (agent:rate-limited, ...) are never removed,
 * and neither are non-agent labels such as `agents:keepalive`. `alsoRemove` names
 * extra agent keys to clear even when the label is not on the PR (a 404 is ignored).
 * Returns the label names expected to remain on the PR.
 */
async function removeOtherConcreteAgentLabels({
  github, context, prNumber, labelNames, registry, keepAgent, alsoRemove = [],
}) {
  const { NON_ROUTING_AGENT_KEYS } = require('./agent_registry.js');
  const concreteKeys = new Set(
    Object.keys(registry?.agents || {}).map((key) => normalise(String(key || '')).toLowerCase()),
  );
  const keep = normalise(String(keepAgent || '')).toLowerCase();
  const isConcrete = (key) => key && concreteKeys.has(key) && !NON_ROUTING_AGENT_KEYS.has(key);
  const toRemove = new Map();
  for (const name of labelNames) {
    const normalized = normalise(String(name || '')).toLowerCase();
    if (!normalized.startsWith('agent:')) continue;
    const key = normalized.slice('agent:'.length);
    if (isConcrete(key) && key !== keep && !toRemove.has(key)) toRemove.set(key, String(name));
  }
  for (const extra of alsoRemove) {
    const key = normalise(String(extra || '')).toLowerCase();
    if (key && key !== keep && !NON_ROUTING_AGENT_KEYS.has(key) && !toRemove.has(key)) {
      toRemove.set(key, `agent:${key}`);
    }
  }
  for (const name of toRemove.values()) {
    try {
      await github.rest.issues.removeLabel({ ...context.repo, issue_number: prNumber, name });
    } catch (error) {
      // A label that is already gone must not abort the switch or the recovery.
      if (error?.status !== 404) throw error;
    }
  }
  const removed = new Set(Array.from(toRemove.keys()).map((key) => `agent:${key}`));
  return labelNames.filter((name) => !removed.has(normalise(String(name || '')).toLowerCase()));
}

async function evaluateKeepaliveLoop({ github: rawGithub, context, core, payload: overridePayload, overridePrNumber, forceRetry, deterministicGatesEnabled = false }) {
  // Wrap github client with rate-limit-aware retry for all API calls
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, task: KEEPALIVE_TASK });
    core?.debug?.('GitHub client wrapped with rate-limit protection');
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const payload = overridePayload || context.payload || {};
  const cache = getGithubApiCache({ github, core });
  let prNumber = overridePrNumber || 0;
  if (cache?.invalidateForWebhook) {
    cache.invalidateForWebhook({
      eventName: context?.eventName,
      payload,
      owner: context?.repo?.owner,
      repo: context?.repo?.repo,
    });
  }

  // Check rate limit status early
  let rateLimitStatus = null;
  let rateLimitDefer = false;
  try {
    rateLimitStatus = await checkRateLimitStatus({ github, core, minRequired: 50 });
    rateLimitDefer = Boolean(rateLimitStatus?.shouldDefer) && !forceRetry;
    if (rateLimitDefer) {
      core?.info?.(`Rate limits exhausted - deferring. Recommendation: ${rateLimitStatus.recommendation}`);
    }
  } catch (error) {
    core?.warning?.(`Rate limit check failed: ${error.message} - continuing anyway`);
  }

  try {
    prNumber = overridePrNumber || await resolvePrNumber({ github, context, core, payload });
    if (!prNumber) {
      return {
        prNumber: 0,
        baseRef: '',
        action: 'skip',
        reason: 'pr-not-found',
      };
    }

    const pr = await fetchPullRequestCached({ github, context, prNumber, core });
    if (!pr) {
      throw new Error(`Failed to fetch PR #${prNumber} for keepalive loop`);
    }
    if (pr.state !== 'open') {
      core?.info?.(`Keepalive skipped for PR #${prNumber}: pr-not-open`);
      // No active PR for the finish job to update.
      return { prNumber: 0, baseRef: '', action: 'skip', reason: 'pr-not-open' };
    }
    // One owner per PR (docs/LABELS.md `agents:local-loop`). The Orchestrator's local loop
    // owns this PR until it hands off (adds agents:keepalive, then removes the label). Hosted
    // keepalive stops here: no label reconciliation, no runner reservation, no summary or
    // fingerprint comment (prNumber 0 keeps the finish job off the PR), no commits.
    const { isLocalLoopOwned } = require('./agent_registry.js');
    if (isLocalLoopOwned(pr.labels)) {
      core?.info?.(`Keepalive skipped for PR #${prNumber}: local-loop (agents:local-loop owns the PR)`);
      return { prNumber: 0, baseRef: '', action: 'skip', reason: 'local-loop' };
    }

    const gateRun = await resolveGateRun({
      github,
      context,
      pr,
      eventName: context.eventName,
      payload,
      core,
    });
    const gateConclusion = gateRun.conclusion;
    const gateNormalized = normalise(gateConclusion).toLowerCase();
    let gateRateLimit = false;

    const config = parseConfig(pr.body || '');
    const labels = Array.isArray(pr.labels)
      ? pr.labels.map((label) => normalise(label.name).toLowerCase())
      : [];

    // Phase 2: Resolve agent via registry helper when an explicit agent:* label is present.
    // Keepalive stays opt-in: no agent label => keepalive disabled.
    const labelObjects = Array.isArray(pr.labels) ? pr.labels : [];
    const agentPrefix = 'agent:';
    let routingLabelCandidates = labelObjects;
    let requestedAgentKeys = [];
    let hasAgentLabel = false;

    // `agent:auto` counts as agent work here (docs/LABELS.md); only control labels are dropped.
    const nonRoutingAgentKeys = new Set(require('./agent_registry.js').CONTROL_AGENT_KEYS);

    try {
      const { loadAgentRegistry } = require('./agent_registry.js');
      const registry = loadAgentRegistry();
      const validAgentKeys = new Set(
        Object.keys(registry.agents || {}).map((key) => normalise(String(key || '')).toLowerCase()),
      );
      validAgentKeys.add('auto');

      const normalizedAgentLabels = labelObjects
        .map((label) => ({
          label,
          normalized: normalise(label.name).toLowerCase(),
        }))
        .filter(({ normalized }) => normalized.startsWith(agentPrefix));

      const routingEntries = normalizedAgentLabels
        .map(({ label, normalized }) => ({
          label,
          key: normalized.slice(agentPrefix.length),
        }))
        .filter(({ key }) => key && !nonRoutingAgentKeys.has(key));

      const registryEntries = routingEntries.filter(({ key }) => validAgentKeys.has(key));
      const entriesForRouting = registryEntries.length > 0 ? registryEntries : routingEntries;

      routingLabelCandidates = entriesForRouting.map(({ label }) => label);
      requestedAgentKeys = Array.from(
        new Set(entriesForRouting.map(({ key }) => key).filter(Boolean)),
      );
    } catch (error) {
      routingLabelCandidates = labelObjects.filter((label) => {
        const normalized = normalise(label.name).toLowerCase();
        if (!normalized.startsWith(agentPrefix)) {
          return false;
        }
        const key = normalized.slice(agentPrefix.length);
        return key && !nonRoutingAgentKeys.has(key);
      });
      requestedAgentKeys = Array.from(
        new Set(
          labels
            .filter((label) => label.startsWith(agentPrefix))
            .map((label) => label.slice(agentPrefix.length))
            .filter((key) => key && !nonRoutingAgentKeys.has(key)),
        ),
      );
    }

    hasAgentLabel = requestedAgentKeys.length > 0;
    let agentType = '';
    let agentRoutingMode = 'default';
    let delegationReason = '';
    let delegationShouldSwitch = false;
    let delegationSource = '';
    let policyVersion = '';
    if (hasAgentLabel) {
      try {
        const { resolveAgentRoutingFromLabels } = require('./agent_registry.js');
        // agent:auto overrides a co-present concrete agent label (#2268). The
        // capacity-stuck runbook says to ADD agent:auto alongside the existing
        // agent:<X>; without this filter, resolveAgentRoutingFromLabels throws on
        // the auto+concrete combination, the catch below disables keepalive, and
        // the runbook silently does the opposite of its intent. Dropping the
        // concrete label here lets auto win and routing stay enabled; the current
        // agent is tracked in delegation state, not via the label.
        const candidateLabels = routingLabelCandidates.length ? routingLabelCandidates : pr.labels;
        const hasAutoLabel = candidateLabels.some(
          (label) => normalise((typeof label === 'object' ? label.name : label) || '').toLowerCase() === 'agent:auto',
        );
        const routingLabels = hasAutoLabel
          ? candidateLabels.filter(
            (label) => normalise((typeof label === 'object' ? label.name : label) || '').toLowerCase() === 'agent:auto',
          )
          : candidateLabels;
        const routing = resolveAgentRoutingFromLabels(routingLabels);
        agentType = routing.agentKey;
        agentRoutingMode = routing.mode;
      } catch (error) {
        // Treat any routing failure (unknown agent, conflicting labels, missing helper)
        // as invalid to avoid enabling keepalive when no downstream runner is eligible.
        hasAgentLabel = false;
        agentType = '';
      }
    }
    const hasHighPrivilege = labels.includes('agent-high-privilege');
    let keepaliveEnabled = config.keepalive_enabled && hasAgentLabel;

    // Operator stop-controls (#2267). The canonical event-driven loop must enforce the
    // documented pause / human-block guardrails itself — previously they lived only on
    // the orchestrator path, so `agents:paused` / `needs-human` did not actually stop
    // the loop from re-dispatching on the next green Gate.
    //   * agents:paused  — operator pause (canonical spelling; agents:pause accepted as a
    //                      transitional alias to match reusable-agents-pr-health).
    //   * needs-human    — hard human-blocker; stays stopped until a human removes it.
    //   * agents:max-runs:0 — explicit "hold" cap. (K>=1 is already enforced by the
    //                      per-PR concurrency group `keepalive-<pr>`, cancel-in-progress:false.)
    const { PAUSE_LABELS } = require('./agent_registry.js');
    const pausedByLabel = PAUSE_LABELS.some((label) => labels.includes(label));
    const humanBlocked = labels.includes('needs-human');
    const runCapZero = labels.includes('agents:max-runs:0');

    const sections = parseScopeTasksAcceptanceSections(pr.body || '');
    const normalisedSections = parseKeepaliveChecklistSections(pr.body || '');
    const combinedChecklist = [normalisedSections?.tasks, normalisedSections?.acceptance]
      .filter(Boolean)
      .join('\n');
    const checkboxCounts = toActionableChecklistCounts(combinedChecklist);
    const taskProgressSnapshot = buildTaskProgressSnapshot(pr.body || '');
    const tasksPresent = checkboxCounts.total > 0;
    const tasksRemaining = checkboxCounts.unchecked > 0;

    // Separate tracking: count task checkboxes and acceptance criteria independently.
    // Tasks = what the agent works on (checkable by agent and auto-reconciliation).
    // Acceptance criteria = what must be independently verified (only verifier or agent).
    // The stop decision requires BOTH to be satisfied.
    const taskCounts = toActionableChecklistCounts(normalisedSections?.tasks || '');
    const acceptanceCounts = toActionableChecklistCounts(normalisedSections?.acceptance || '');
    const allTasksDone = taskCounts.total === 0 || taskCounts.unchecked === 0;
    const allCriteriaMet = acceptanceCounts.total === 0 || acceptanceCounts.unchecked === 0;
    const allComplete = tasksPresent && !tasksRemaining && allTasksDone && allCriteriaMet;

    if (core && taskCounts.total > 0) {
      core.info(`[separate-tracking] Tasks: ${taskCounts.checked}/${taskCounts.total}, Acceptance: ${acceptanceCounts.checked}/${acceptanceCounts.total}`);
    }

    // Mechanical scope enforcement: extract file patterns from the scope
    // section and validate the PR diff against them.  This catches scope
    // violations that checkbox-based tracking would miss entirely.
    const scopePatterns = extractScopePatterns(sections?.scope || '');
    let scopeCompliance = { compliant: true, inScope: [], outOfScope: [], patterns: scopePatterns };
    if (scopePatterns.length > 0) {
      try {
        const prFiles = await fetchPrFilesCached({ github, context, prNumber, core });
        const fileNames = prFiles.map(f => f.filename);
        scopeCompliance = validateScopeCompliance(fileNames, scopePatterns);
        if (!scopeCompliance.compliant && core) {
          core.warning(
            `Scope violation: ${scopeCompliance.outOfScope.length} file(s) outside declared scope patterns. ` +
            `Out-of-scope: ${scopeCompliance.outOfScope.slice(0, 5).join(', ')}${scopeCompliance.outOfScope.length > 5 ? '...' : ''}`
          );
        }
      } catch (scopeError) {
        if (core) core.warning(`Scope validation failed: ${scopeError.message}`);
      }
    }

    let stateResult;
    try {
      stateResult = await loadKeepaliveState({
        github,
        context,
        prNumber,
        trace: config.trace,
      });
    } catch (error) {
      if (isKeepaliveStateReadError(error)) {
        core?.warning?.(
          `Keepalive state could not be read for PR #${prNumber}; ending round as wait (state-unreadable) without writing state: ${error.message}`,
        );
        return {
          prNumber,
          prRef: pr.head.ref || '',
          baseRef: pr.base?.ref || '',
          headSha: pr.head.sha || '',
          action: 'wait',
          reason: 'state-unreadable',
          promptMode: 'normal',
          promptFile: PROMPT_ROUTES.normal.file,
          executionProfile: null,
          gateConclusion,
          config,
          iteration: 0,
          maxIterations: toPositiveInteger(config.max_iterations, 0) || 12,
          failureThreshold: toNumber(config.failure_threshold, 3),
          checkboxCounts,
          taskProgressSnapshot,
          hasAgentLabel,
          hasHighPrivilege,
          agentType,
          agentRoutingMode,
          delegationReason,
          delegationShouldSwitch,
          delegationSource,
          policyVersion,
          taskAppendix: '',
          deterministicGates: null,
          keepaliveEnabled,
          stateCommentId: 0,
          state: {},
          forceRetry: Boolean(forceRetry),
          hasConflict: false,
          conflictSource: null,
          conflictFiles: [],
          roundsWithoutTaskCompletion: 0,
          rateLimitStatus,
          scopeCompliance,
        };
      }
      throw error;
    }
    const state = normalizePersistedKeepaliveState(stateResult.state || {});
    let completion = null;
    try {
      completion = await loadLatestCompletion({ github, context, prNumber });
      const completionReason = completion?.completion?.reason;
      const backoffs = completion?.rate_limit_receipts || [];
      const expired = backoffs.filter(record => rateLimitExpired(record));
      const active = backoffs.filter(record => !rateLimitExpired(record));
      const producedWork = completionProducedWork(completion);
      const drained = producedWork ||
        (expired.length > 0 && active.length === 0);
      const clearTried = labels.filter(label => label.startsWith('agents:tried-') &&
        (producedWork || expired.some(record =>
          label === `agents:tried-${record.provider}`)));
      for (const label of clearTried) {
        try {
          await github.rest.issues.removeLabel({
            ...context.repo, issue_number: prNumber, name: label,
          });
          labels.splice(labels.indexOf(label), 1);
        } catch (error) {
          // A missing tried-* label must not abort rate-limit label reconciliation.
          if (error?.status !== 404) throw error;
        }
      }
      for (const record of expired) {
        core?.info?.(`rate_limited receipt expired; ${record.provider} eligible`);
      }
      if (completionReason === 'rate_limited' && !drained && !labels.includes('agent:rate-limited')) {
        await github.rest.issues.addLabels({
          ...context.repo, issue_number: prNumber, labels: ['agent:rate-limited'],
        });
      } else if (drained && active.length === 0 && labels.includes('agent:rate-limited')) {
        try {
          await github.rest.issues.removeLabel({
            ...context.repo, issue_number: prNumber, name: 'agent:rate-limited',
          });
        } catch (error) {
          // A missing rate-limited marker must not abort receipt reconciliation.
          if (error?.status !== 404) throw error;
        }
      }
    } catch (error) {
      core?.warning?.(`Could not reconcile provider completion: ${error.message}`);
    }
    // Only callers with the pre-agent execution step may enable this contract.
    // Consumer event hubs activate it when their corresponding runner is shipped.
    let prForAcceptanceGates = pr;
    if (deterministicGatesEnabled && allTasksDone && tasksPresent) {
      prForAcceptanceGates = await persistCanonicalAcceptanceBodiesIfNeeded({
        github, context, core, pr,
      });
    }
    const deterministicGates = deterministicGatesEnabled && allTasksDone && tasksPresent
      ? await acceptanceGatePlan({ github, context, pr: prForAcceptanceGates, state }) : null;

    // Sweep and event wakeups share startup recovery and agent:auto delegation.
    const { recentInstallFailures } = require('./agent_delegation_policy.js');
    const installFailures = recentInstallFailures(completion);
    let recoveringInstallFailure = installFailures.has(agentType) ||
      (agentRoutingMode === 'auto' && installFailures.has(state.current_agent));
    if (agentRoutingMode === 'auto' || recoveringInstallFailure) {
      try {
        const { decideNextAgent, fetchRouteWeights, resolveRoundKind, DEFAULT_ROUTE_WEIGHTS_URL } =
          require('./agent_delegation_policy.js');
        const { loadAgentRegistry } = require('./agent_registry.js');
        const registry = loadAgentRegistry();
        // Build secrets availability from env vars set by the workflow
        const secrets = {};
        if (process.env.HAS_CODEX_AUTH === 'true') secrets.CODEX_AUTH_JSON = true;
        if (process.env.HAS_CLAUDE_AUTH === 'true') secrets.CLAUDE_AUTH_JSON = true;
        if (process.env.HAS_CLAUDE_OAUTH === 'true') secrets.CLAUDE_CODE_OAUTH_TOKEN = true;
        if (process.env.HAS_CURSOR_AUTH === 'true') secrets.CURSOR_API_KEY = true;
        if (process.env.HAS_MUSE_AUTH === 'true') secrets.META_API_KEY = true;
        if (process.env.HAS_GEMINI_AUTH === 'true') secrets.GEMINI_OAUTH_CREDS = true;
        const workflowPath = process.env.GITHUB_WORKFLOW === 'Agents Gate Followups'
          ? '.github/workflows/agents-81-gate-followups.yml'
          : '.github/workflows/agents-keepalive-loop.yml';
        const workflowText = fs.existsSync(workflowPath) ? fs.readFileSync(workflowPath, 'utf8') : '';
        const runnableAgents = Object.keys(registry.agents || {}).filter((key) => (
          new RegExp(`^  run-${key}:`, 'm').test(workflowText)
        ));
        const routeWeightsUrl = process.env.ROUTE_WEIGHTS_URL || DEFAULT_ROUTE_WEIGHTS_URL;
        const routeWeights = await fetchRouteWeights({ url: routeWeightsUrl });
        const roundKind = resolveRoundKind({ labels, state });
        // Original-case label names, so removals target the exact label on the PR.
        // Filter labelObjects against the reconciled labels set so that cleared
        // agents:tried-* labels are never passed back into decideNextAgent.
        const activeLabels = new Set(labels);
        let routingLabelNames = labelObjects.map((label) => String(label?.name ?? label ?? ''))
          .filter((name) => activeLabels.has(normalise(name).toLowerCase()));
        const decide = () => decideNextAgent({
          // Include PR identity so empty/legacy keepalive state still seeds
          // exploration from the live PR rather than the degenerate seed 0.
          state: { ...state, pr_number: prNumber },
          completion,
          labels: routingLabelNames.map((name) => normalise(name).toLowerCase()),
          secrets,
          registry,
          runnableAgents,
          routeWeights,
          roundKind,
          core,
        });
        let decision = decide();
        // Recover PRs left with two concrete agent labels by an earlier switch that
        // only removed the previous agent's label. When the agent of the last switch
        // (from delegation_log) is one of the labelled agents, keep its label, drop
        // the others and evaluate again in this round. Otherwise the conflict is not
        // ours to resolve: wait.
        if (decision.reason === 'multiple-agent-labels' && !decision.agent &&
          !pausedByLabel && !humanBlocked && !runCapZero) {
          const { NON_ROUTING_AGENT_KEYS } = require('./agent_registry.js');
          const concreteKeys = new Set(
            Object.keys(registry.agents || {}).map((key) => normalise(String(key || '')).toLowerCase()),
          );
          const delegationLog = Array.isArray(state.delegation_log) ? state.delegation_log : [];
          const lastChosenAgent = normalise(String(delegationLog[delegationLog.length - 1]?.chosen_agent || '')).toLowerCase();
          const labelled = Array.from(new Set(routingLabelNames
            .map((name) => normalise(name).toLowerCase())
            .filter((name) => name.startsWith('agent:'))
            .map((name) => name.slice('agent:'.length))
            .filter((key) => concreteKeys.has(key) && !NON_ROUTING_AGENT_KEYS.has(key))));
          if (lastChosenAgent && labelled.includes(lastChosenAgent)) {
            core?.info?.(
              `Recovering multiple agent labels (${labelled.join(', ')}): keeping agent:${lastChosenAgent}`
            );
            routingLabelNames = await removeOtherConcreteAgentLabels({
              github, context, prNumber, labelNames: routingLabelNames, registry, keepAgent: lastChosenAgent,
            });
            decision = decide();
          }
        }
        recoveringInstallFailure ||= installFailures.has(decision.previousAgent);
        if (decision.agent) {
          if (decision.shouldSwitch && !pausedByLabel && !humanBlocked && !runCapZero && keepaliveEnabled) {
            agentRoutingMode = 'auto';
            await github.rest.issues.addLabels({
              ...context.repo, issue_number: prNumber,
              labels: ['agent:auto', `agents:tried-${decision.previousAgent}`],
            });
            // Preserve one concrete route label alongside agent:auto. Always apply
            // the new agent even when the previous label is already absent: nesting
            // the add behind a previous-label match left agent:auto-only PRs without
            // a concrete route after a rate-limit switch from the completion provider.
            // Remove every other concrete agent label, not only the previous
            // agent's: under agent:auto the agent that ran last is often not the
            // one whose label the PR carries, and a leftover label makes the next
            // round wait on multiple-agent-labels for good. A missing label (404)
            // must not abort the same-evaluate switch: otherwise the rate_limited
            // catch clears the decided agent.
            routingLabelNames = await removeOtherConcreteAgentLabels({
              github, context, prNumber, labelNames: routingLabelNames, registry,
              keepAgent: decision.agent,
              alsoRemove: decision.previousAgent ? [decision.previousAgent] : [],
            });
            await github.rest.issues.addLabels({
              ...context.repo, issue_number: prNumber, labels: [`agent:${decision.agent}`],
            });
          }
          agentType = decision.agent;
          delegationReason = decision.reason;
          delegationShouldSwitch = Boolean(decision.shouldSwitch);
          delegationSource = decision.delegationSource || 'static';
          policyVersion = decision.policy_version || '';
          core?.info?.(
            `Delegation policy: ${decision.agent} (${decision.reason}, ` +
            `switch=${decision.shouldSwitch}, source=${delegationSource})`
          );
          if (policyVersion) {
            core?.info?.(`Route-weights policy version: ${policyVersion}`);
          }
        } else {
          core?.warning?.(`Delegation policy returned no agent: ${decision.reason}`);
          if (['multiple-agent-labels', 'rate-limited-no-alternatives', 'install-failed-no-alternatives'].includes(decision.reason)) {
            agentType = '';
            hasAgentLabel = false;
            keepaliveEnabled = false;
            delegationReason = decision.reason;
            delegationShouldSwitch = false;
            delegationSource = decision.delegationSource || 'static';
            policyVersion = '';
          }
        }
      } catch (err) {
        core?.warning?.(`Delegation policy failed, keeping ${agentType}: ${err.message}`);
        if (completion?.completion?.reason === 'rate_limited' || recoveringInstallFailure) {
          // Never turn a policy or label-write error into a retry of the provider
          // whose authoritative completion reported a quota or startup failure.
          delegationReason = recoveringInstallFailure
            ? 'install-failed-delegation-failed' : 'rate-limited-delegation-failed';
          agentType = '';
          hasAgentLabel = false;
          keepaliveEnabled = false;
          delegationShouldSwitch = false;
        }
      }
    }

    const configuredAgent = _agentRegistry.agents?.[agentType];
    const workflowPath = process.env.GITHUB_WORKFLOW === 'Agents Gate Followups'
      ? '.github/workflows/agents-81-gate-followups.yml'
      : '.github/workflows/agents-keepalive-loop.yml';
    const workflowText = fs.existsSync(workflowPath) ? fs.readFileSync(workflowPath, 'utf8') : '';
    const workflowDeclaresRunner = new RegExp(`^  run-${agentType}:`, 'm').test(workflowText);
    const runnerUnavailable = Boolean(
      configuredAgent && (
        configuredAgent.enabled === false ||
        !configuredAgent.runner_workflow ||
        configuredAgent.capabilities?.pr_keepalive !== true ||
        !workflowDeclaresRunner
      ),
    );

    // Prefer state iteration unless config explicitly sets it (0 from config is default, not explicit)
    const configHasExplicitIteration = config.iteration > 0;
    const iteration = configHasExplicitIteration ? config.iteration : toNumber(state.iteration, 0);
    const configMaxIterations = toPositiveInteger(config.max_iterations, 0);
    const stateMaxIterations = toPositiveInteger(state.max_iterations, 0);
    const maxIterations = configMaxIterations || stateMaxIterations || 12;
    const failureThreshold = toNumber(config.failure_threshold ?? state.failure_threshold, 3);
    // Default 3 rounds allows 2 fix attempts before stopping (round 1 = fix,
    // round 2 = fix retry, round 3 = stop).  Previous default of 2 only
    // allowed 1 fix attempt, which was insufficient for multi-issue lint failures.
    const completeGateFailureMax = Math.max(
      1,
      toNumber(config.complete_gate_failure_rounds ?? state.complete_gate_failure_rounds_max, 3),
    );

    // Evidence-based productivity tracking
    // Uses multiple signals to determine if work is being done:
    // 1. File changes (primary signal)
    // 2. Task completion progress
    // 3. Historical productivity trend
    const lastFilesChanged = toNumber(state.last_files_changed, 0);
    const prevFilesChanged = toNumber(state.prev_files_changed, 0);
    const hasRecentFailures = Boolean(state.failure?.count > 0);

    // Track task completion trend
    const previousTasks = state.tasks || {};
    const prevUnchecked = toNumber(previousTasks.unchecked, checkboxCounts.unchecked);
    const rawCompletionDelta = prevUnchecked - checkboxCounts.unchecked;
    // Credit task completion whenever unchecked count decreased, even if the
    // total changed (e.g., parent-child cascade added new sub-tasks, or tasks
    // were manually added to the PR body).  Previously, totalsStable being
    // false zeroed all credit and caused false "unproductive" readings.
    const tasksCompletedSinceLastRound = rawCompletionDelta > 0
      ? rawCompletionDelta
      : 0;

    // Track consecutive rounds without task completion (surfaced in the agent prompt).
    // When forceRetry is active (user added agent:retry), reset the counter — the
    // human explicitly judged the agent productive enough to continue.
    const prevRoundsWithoutCompletion = toNumber(state.rounds_without_task_completion, 0);
    // Surface the persisted streak in the agent prompt. Increment only in
    // updateKeepaliveLoopSummary after a hosted agent round finishes; do not
    // pre-increment here (that over-counted the next dispatch after Gate waits).
    const roundsWithoutTaskCompletion = forceRetry
      ? 0
      : tasksCompletedSinceLastRound > 0
        ? 0
        : prevRoundsWithoutCompletion;

    // Track consecutive zero-activity rounds (no files + no tasks completed).
    // Treat the persisted state as the source of truth; updateKeepaliveLoopSummary
    // increments or resets this counter after each agent run.
    // forceRetry resets this counter as well — the user wants a fresh start.
    const zeroActivityThreshold = ZERO_ACTIVITY_ROUND_THRESHOLD;
    const persistedConsecutiveZeroActivityRounds = forceRetry
      ? 0
      : toNumber(state.consecutive_zero_activity_rounds, 0);
    const shouldStopForZeroActivity = persistedConsecutiveZeroActivityRounds >= zeroActivityThreshold;
    const dispatchRefusalStop = evaluateDispatchRefusalStop(state, {
      headSha: pr.head.sha,
      agentType,
    });
    const shouldStopForDispatchRefusal = dispatchRefusalStop.stopped;

    const prevCompleteGateFailureRounds = toNumber(state.complete_gate_failure_rounds, 0);
    // Only increment the complete-gate-failure counter when gate actually failed
    // (not when cancelled/pending, which are transient states that shouldn't
    // consume the fix budget).
    const completeGateFailureRounds = allComplete && gateNormalized === 'failure'
      ? prevCompleteGateFailureRounds + 1
      : allComplete && gateNormalized !== 'success'
        ? prevCompleteGateFailureRounds // preserve count but don't increment for transient states
        : 0;

    // Track consecutive fix attempts.  After fixAttemptMax rounds of trying
    // to fix the same gate failure, bypass the gate and continue with tasks.
    // This prevents lint/type-check/test failures from blocking all progress.
    const fixAttemptMax = 2;
    const consecutiveFixRounds = toNumber(state.consecutive_fix_rounds, 0);

    // Calculate productivity score (0-100)
    // This is evidence-based: higher score = more confidence work is happening.
    // Includes a cumulative track-record signal: agents that have completed tasks
    // historically get credit even if the last 2 rounds were quiet (CI fixes, etc).
    const totalTasksCompleted = toNumber(state.total_tasks_completed, 0);
    let productivityScore = 0;
    if (lastFilesChanged > 0) productivityScore += Math.min(40, lastFilesChanged * 10);
    if (tasksCompletedSinceLastRound > 0) productivityScore += Math.min(40, tasksCompletedSinceLastRound * 20);
    if (prevFilesChanged > 0 && iteration > 1) productivityScore += 10; // Recent historical activity
    if (!hasRecentFailures) productivityScore += 10; // No failures is a positive signal
    // Cumulative track record: an agent that has completed tasks before is more
    // likely to be productive in subsequent rounds.  Give it enough credit to
    // stay above the isProductive threshold during CI-fix / infrastructure lulls.
    if (totalTasksCompleted > 0 && iteration > 1) productivityScore += Math.min(20, totalTasksCompleted * 5);

    // An iteration is productive if it has a reasonable productivity score
    const isProductive = productivityScore >= 20 && !hasRecentFailures;

    // max_iterations is the ordinary per-PR budget. Once reached, stop the
    // current strategy; a single forced recovery lease may cross it once.
    const hasMaxIterations = maxIterations > 0;
    const reachedMaxIterations = hasMaxIterations && iteration >= maxIterations;
    // A force retry is a single, explicit recovery lease. It may cross the
    // persisted round budget once; the summary step prevents a forced run from
    // recursively dispatching another forced run.
    const shouldStopForMaxIterations = reachedMaxIterations && !forceRetry;

    // Build task appendix for the agent prompt (after state load for reconciliation info)
    const appendixSections = await resolveAppendixAcceptanceSections(
      normalisedSections,
      deterministicGates,
      prForAcceptanceGates.body !== pr.body ? { ...prForAcceptanceGates } : pr,
    );
    const taskAppendix = [
      deterministicGatePrompt(deterministicGates),
      buildTaskAppendix(
        appendixSections,
        checkboxCounts,
        { ...state, rounds_without_task_completion: roundsWithoutTaskCompletion },
        { prBody: pr.body },
      ),
    ].filter(Boolean).join('\n\n');

    // Check for merge conflicts - this takes priority over other work
    let conflictResult = { hasConflict: false };
    try {
      conflictResult = await detectConflicts(github, context, prNumber, pr.head.sha);
      if (conflictResult.hasConflict && core) {
        core.info(`Merge conflict detected via ${conflictResult.primarySource}. Files: ${conflictResult.files?.join(', ') || 'unknown'}`);
      }
    } catch (conflictError) {
      if (core) core.warning(`Conflict detection failed: ${conflictError.message}`);
    }

    let action = 'wait';
    let reason = 'pending';
    const verificationStatus = normalise(state?.verification?.status)?.toLowerCase();
    const verificationDone = ['done', 'verified', 'complete'].includes(verificationStatus);
    const verificationFailed = ['fail', 'failed', 'not_met'].includes(verificationStatus);
    const verificationAttempted = Boolean(state?.verification?.iteration);
    const verificationAttemptCount = toNumber(state?.verification?.attempt_count, 0);
    const maxVerificationAttempts = 2;
    // Require verification to PASS before stopping.  If verification was attempted
    // but failed, re-run the agent to fix the gaps — up to maxVerificationAttempts.
    // This prevents premature stop when the verifier identifies unmet criteria.
    const needsVerification = allComplete && !verificationDone && !verificationAttempted;
    const needsVerificationRetry = allComplete && verificationFailed
      && (verificationAttemptCount < maxVerificationAttempts || forceRetry);

    // Only treat GitHub API conflicts as definitive (mergeable_state === 'dirty')
    // CI-log based conflict detection has too many false positives from commit messages
    // and should not block fix_ci mode when Gate fails with actual code errors
    const hasDefinitiveConflict = conflictResult.hasConflict &&
      conflictResult.primarySource === 'github-api';

    // Operator stop-controls (#2267) take precedence over every dispatch decision so a
    // paused or human-blocked PR never re-dispatches an agent, even on a green Gate.
    if (pausedByLabel) {
      action = 'skip';
      reason = 'paused';
    } else if (humanBlocked) {
      action = 'skip';
      reason = 'needs-human';
    } else if (runCapZero) {
      action = 'skip';
      reason = 'run-cap-zero';
    // Conflict resolution takes highest priority ONLY for definitive conflicts
    } else if (hasDefinitiveConflict && hasAgentLabel && keepaliveEnabled) {
      if (mergePushRefusedBlocksHead(completion, pr.head.sha)) {
        action = 'skip';
        reason = 'workflow-merge-push-refused';
      } else if (await mainChangedWorkflowFilesSinceMergeBase(github, context, pr)) {
        core?.info?.(
          'Main changed workflow files since the merge base; handing conflict resolution to a local agent.',
        );
        action = 'skip';
        reason = 'main-workflow-conflict-handoff';
      } else {
        action = 'conflict';
        reason = `merge-conflict-${conflictResult.primarySource || 'detected'}`;
      }
    } else if (['rate-limited-no-alternatives', 'rate-limited-delegation-failed',
      'install-failed-no-alternatives', 'install-failed-delegation-failed'].includes(delegationReason)) {
      action = 'wait';
      reason = delegationReason;
    } else if (runnerUnavailable) {
      action = 'skip';
      reason = `no-runner-for-agent:${agentType}`;
    } else if (delegationReason === 'multiple-agent-labels') {
      action = 'wait';
      reason = delegationReason;
    } else if (!hasAgentLabel) {
      action = 'wait';
      reason = 'missing-agent-label';
    } else if (!keepaliveEnabled) {
      action = 'skip';
      reason = 'keepalive-disabled';
    } else if (!tasksPresent) {
      action = 'stop';
      reason = 'no-checklists';
    } else if (shouldStopForMaxIterations) {
      action = 'stop';
      reason = 'round-budget-exhausted';
    } else if (gateNormalized !== 'success') {
      // Handle cancelled gate first (transient — should not consume fix budget)
      if (gateNormalized === 'cancelled') {
        if (rateLimitDefer) {
          action = 'defer';
          reason = 'rate-limit-exhausted';
        } else {
          gateRateLimit = await detectRateLimitCancellation({
            github,
            context,
            runId: gateRun.runId,
            core,
          });
          if (gateRateLimit) {
            if (tasksRemaining && !rateLimitDefer) {
              // Rate limits are infrastructure noise; proceed with work when tokens remain.
              action = 'run';
              reason = 'bypass-rate-limit-gate';
              if (core) core.info('Gate cancelled due to rate limits - bypassing Gate');
            } else {
              action = 'wait';
              reason = 'gate-cancelled';
            }
          } else if (forceRetry && tasksRemaining) {
            action = 'run';
            reason = 'force-retry-cancelled';
            if (core) core.info(`Force retry enabled: bypassing cancelled gate (rate_limit=${gateRateLimit})`);
          } else {
            action = 'wait';
            reason = 'gate-cancelled-transient';
          }
        }
      } else if (allComplete) {
        // All tasks complete, but Gate is still pending for this head — wait.
        if (!gateNormalized) {
          action = 'wait';
          reason = 'gate-pending';
        } else {
          // All tasks complete but gate failing — try to fix CI before stopping.
          // This ensures at least one fix attempt is made before giving up, and
          // that transient cancelled rounds don't consume the fix budget.
          const gateFailure = await classifyGateFailure({ github, context, pr, core });
          if (forceRetry) {
            // A terminal recovery lease must perform recovery work, even after
            // the ordinary complete-Gate/fix budgets are exhausted. The summary
            // consumes the lease after this single non-recursive fix attempt.
            action = 'fix';
            reason = `force-retry-fix-${gateFailure.failureType || 'complete-gate'}`;
            if (core) core.info(`Forced recovery: retrying complete Gate failure (${gateFailure.failureType || 'unknown'}).`);
          } else if (gateFailure.shouldFixMode && consecutiveFixRounds < fixAttemptMax) {
            // Fix is possible and we haven't exhausted fix attempts — try to fix
            action = 'fix';
            reason = `fix-${gateFailure.failureType}`;
            if (core) core.info(`All tasks complete, gate failing (${gateFailure.failureType}) — dispatching fix attempt ${consecutiveFixRounds + 1}/${fixAttemptMax}`);
          } else if (completeGateFailureRounds >= completeGateFailureMax) {
            // Fix attempts exhausted or non-fixable — stop
            action = 'stop';
            reason = 'complete-gate-failure-max';
          } else {
            // Non-fixable failure, but haven't hit max rounds yet — wait
            action = 'wait';
            reason = 'gate-not-success';
          }
        }
      } else {
        // Gate failed with tasks remaining
        const gateFailure = await classifyGateFailure({ github, context, pr, core });
        if (gateFailure.shouldFixMode && gateNormalized === 'failure' && consecutiveFixRounds >= fixAttemptMax && tasksRemaining) {
          // Already tried to fix this gate failure type — continue with tasks.
          // The gate failure can be addressed later or by a future iteration
          // that incidentally resolves it.
          action = 'run';
          reason = `bypass-fix-${gateFailure.failureType}`;
          if (core) core.info(`Bypassing gate fix after ${consecutiveFixRounds} consecutive fix rounds — continuing with tasks.`);
        } else if (gateFailure.shouldFixMode && gateNormalized === 'failure') {
          action = 'fix';
          reason = `fix-${gateFailure.failureType}`;
        } else if (forceRetry && tasksRemaining) {
          // forceRetry can also bypass non-success gates (user explicitly wants to retry)
          action = 'run';
          reason = 'force-retry-gate';
          if (core) core.info(`Force retry enabled: bypassing gate conclusion '${gateNormalized}'`);
        } else {
          action = 'wait';
          reason = gateNormalized ? 'gate-not-success' : 'gate-pending';
        }
      }
    } else if (deterministicGates && !deterministicGates.complete) {
      action = 'run';
      reason = 'verify-acceptance';
    } else if (allComplete) {
      if (needsVerification) {
        action = 'run';
        reason = 'verify-acceptance';
      } else if (needsVerificationRetry) {
        // Verifier ran but returned FAIL — re-run agent to address the gaps
        action = 'run';
        reason = 'fix-verification-gaps';
        if (core) core.info(`Verification failed (attempt ${verificationAttemptCount}/${maxVerificationAttempts}) — re-running agent to fix gaps`);
      } else if (verificationDone) {
        action = 'stop';
        reason = 'tasks-complete';
      } else if (verificationAttemptCount >= maxVerificationAttempts) {
        // Exhausted verification retries — stop but flag as incomplete verification
        action = 'stop';
        reason = 'verification-exhausted';
        if (core) core.warning(`Verification failed after ${verificationAttemptCount} attempts — stopping with unverified acceptance criteria`);
      } else {
        action = 'stop';
        reason = 'tasks-complete';
      }
    } else if (shouldStopForDispatchRefusal && !forceRetry) {
      action = 'stop';
      reason = 'dispatch-refused';
      if (core) {
        core.warning(
          `Dispatcher refused ${dispatchRefusalStop.count} consecutive agent starts on this head — stopping until ` +
          'a new head, a different agent, or 24 hours since the last refusal.',
        );
      }
    } else if (shouldStopForZeroActivity) {
      // Zero file changes and zero task completion for multiple consecutive rounds = infrastructure failure.
      // Stop immediately — no amount of retries will help without manual intervention.
      action = 'stop';
      reason = 'zero-activity-infrastructure';
      if (core) {
        core.warning(
          `Agent produced 0 file changes and 0 tasks completed for ${persistedConsecutiveZeroActivityRounds} consecutive rounds — likely infrastructure failure (auth, permissions, sandbox). Stopping.`,
        );
      }
    } else if (tasksRemaining) {
      action = 'run';
      reason = 'ready';
    }

    // Another hosted round would repeat work GitHub already refused for this exact head, whether it
    // would be reached as a normal round, a Gate-failure fix, or a Gate bypass. Forced retries stay.
    if (
      ['run', 'fix'].includes(action) &&
      !forceRetry &&
      tasksRemaining &&
      workflowRefusalBlocksHead(completion, pr.head.sha, normalisedSections?.tasks)
    ) {
      core?.info?.(
        `Head ${pr.head.sha} already had its workflow-file changes refused and every open ` +
          `task needs those files (was ${action}: ${reason}); a local agent must apply ` +
          'refused-workflow-files.patch.',
      );
      action = 'skip';
      reason = 'workflow-file-refused';
    }

    // Scope enforcement: if all tasks appear complete but there are scope
    // violations, block the tasks-complete stop.  The agent must clean up
    // out-of-scope changes before the PR can be considered done.
    if (action === 'stop' && reason === 'tasks-complete' && !scopeCompliance.compliant) {
      action = 'run';
      reason = 'scope-violation';
      if (core) {
        core.warning(
          `Blocking tasks-complete stop: ${scopeCompliance.outOfScope.length} file(s) outside declared scope. ` +
          `Agent must revert or justify out-of-scope changes.`
        );
      }
    }

    if (
      rateLimitDefer &&
      ['run', 'fix', 'review', 'conflict'].includes(action) &&
      reason !== 'bypass-rate-limit-gate'
    ) {
      action = 'defer';
      reason = 'rate-limit-exhausted';
    }

    // For verification steps, prefer a different agent than the one that did
    // the implementation work.  This avoids the structural problem where the
    // same model that produced the work also verifies it — a conflict of
    // interest that led to false PASS verdicts in PR #228.
    const isVerificationReason = reason === 'verify-acceptance' || reason === 'fix-verification-gaps';
    let verifierAgentType = agentType;
    if (isVerificationReason) {
      let heldAgents = new Set();
      try {
        const { loadRouteWeightsWithStatus, formatRouteWeightsStatus, DEFAULT_ROUTE_WEIGHTS_URL } =
          require('./agent_delegation_policy.js');
        const loaded = await loadRouteWeightsWithStatus({
          url: process.env.ROUTE_WEIGHTS_URL || DEFAULT_ROUTE_WEIGHTS_URL,
        });
        if (!loaded.document) {
          // Fail open, but say so: an unreadable export must not read as "no holds".
          core?.warning?.(`Verification step: capacity holds unreadable, none applied (${formatRouteWeightsStatus(loaded)})`);
        }
        // Gap repair uses the same verifier to make implementation changes, so
        // legacy rows for either task can hold that worker.
        const taskTypes = reason === 'verify-acceptance' ? ['review'] : ['review', 'implement'];
        heldAgents = heldAgentsFromRouteWeights(loaded.document, taskTypes);
      } catch (holdError) {
        core?.warning?.(`Verification step: capacity holds unreadable, none applied (${holdError.message})`);
      }
      if (heldAgents.size && core) {
        core.info(`Verification step: skipping agents the Orchestrator router has shed: ${[...heldAgents].sort().join(', ')}`);
      }
      const independent = resolveIndependentVerifier({
        agentType,
        configuredVerifier: config.verifier_agent,
        registry: _agentRegistry,
        env: process.env,
        workflowText,
        heldAgents,
      });
      verifierAgentType = independent.agent;
      if (independent.source === 'capacity-held') {
        action = 'defer';
        reason = 'verification-capacity-held';
        core?.warning?.(
          'Verification capacity held (blocked=1, drainable_now=0). ' +
          'The next Keepalive evaluation will check the router export again.',
        );
      } else if (verifierAgentType !== agentType && core) {
        core.info(`Verification step: switching agent from ${agentType} to ${verifierAgentType} for independent verification (${independent.source})`);
      } else if (verifierAgentType === agentType && core) {
        core.warning(`Verification step runs on the implementing agent ${agentType}: no other keepalive-capable agent has credentials in this repository (${independent.source}).`);
      }
    }
    const resolvedAgentType = isVerificationReason ? verifierAgentType : agentType;

    // Refusals are recorded against the agent that was dispatched, which for an independent
    // verification round is the verifier, so check the pause against that same agent.
    const executionRefusalStop = evaluateDispatchRefusalStop(state, {
      headSha: pr.head.sha,
      agentType: resolvedAgentType,
    });
    if (executionRefusalStop.stopped && ['run', 'fix'].includes(action) && !forceRetry) {
      action = 'stop';
      reason = 'dispatch-refused';
      if (core) {
        core.warning(
          `Dispatcher refused ${executionRefusalStop.count} consecutive agent starts on this head — stopping until ` +
          'a new head, a different agent, or 24 hours since the last refusal.',
        );
      }
    }

    // Apply the failure-threshold pause against the final chosen execution
    // action and agent (after scope enforcement, rate-limit deferral, and
    // independent-verifier routing) without weakening hard stop/skip gates.
    const failurePause = resolveAgentRunFailurePause({
      failure: state.failure,
      failureThreshold,
      forceRetry,
      headSha: pr.head.sha,
      previousHeadSha: state.head_sha || state.deterministic_gates?.head_sha || '',
      agentType: resolvedAgentType,
      previousAgent: state.current_agent,
      recoveryLease: state.recovery_lease,
      action,
    });
    if (failurePause.atThreshold) {
      const wouldExecute = ['run', 'fix', 'review', 'conflict'].includes(action);
      const transientGateWait =
        action === 'wait' &&
        reason === 'gate-cancelled-transient' &&
        tasksRemaining;
      if (wouldExecute || transientGateWait) {
        action = 'wait';
        reason = 'failure-threshold';
        if (core) {
          const topology = process.env.GITHUB_WORKFLOW === 'Agents Gate Followups' ? 'consumer' : 'root';
          const releaseHint = buildKeepaliveRecoveryText(topology).pauseClearEvents;
          core.info(
            `Agent-run failure threshold reached (${failurePause.count}/${failurePause.threshold}); ` +
            `paused until ${releaseHint}.`,
          );
        }
      }
    }

    const promptScenario = normalise(config.prompt_scenario);
    const promptModeOverride = normalise(config.prompt_mode);
    const promptFileOverride = normalise(config.prompt_file);
    const promptRoute = resolvePromptRouting({
      scenario: promptScenario,
      mode: promptModeOverride,
      action,
      reason,
    });
    const promptMode = promptModeOverride || promptRoute.mode;
    const promptFile = promptFileOverride || promptRoute.file;

    const requestedExecutionProfile = normalise(config.execution_profile)
      || normalise(process.env.INPUT_EXECUTION_PROFILE)
      || 'codex-default';
    let executionProfile = null;
    if (AGENT_EXECUTION_ACTIONS.has(action) && resolvedAgentType === 'codex') {
      try {
        const { resolveExecutionProfile } = require('./agent_registry.js');
        executionProfile = resolveExecutionProfile(requestedExecutionProfile);
        if (executionProfile.agent !== 'codex') {
          throw new Error(
            `Execution profile ${executionProfile.id} routes to ${executionProfile.agent}; keepalive codex runner requires codex`,
          );
        }
        core?.info?.(
          `Resolved execution profile ${executionProfile.id}: model=${executionProfile.model}, ` +
            `fallback=${executionProfile.fallback_model || ''}`,
        );
      } catch (profileError) {
        throw new Error(`Invalid keepalive execution profile: ${profileError.message}`);
      }
    } else if (core && requestedExecutionProfile !== 'codex-default') {
      core.info(
        `Skipping execution profile validation for non-Codex/non-execution action ` +
          `${resolvedAgentType || '(none)'}/${action || '(none)'}`,
      );
    }

    return {
      prNumber,
      prRef: pr.head.ref || '',
      baseRef: pr.base?.ref || '',
      headSha: pr.head.sha || '',
      action,
      reason,
      promptMode,
      promptFile,
      executionProfile,
      gateConclusion,
      config,
      iteration,
      maxIterations,
      failureThreshold,
      checkboxCounts,
      taskProgressSnapshot,
      hasAgentLabel,
      hasHighPrivilege,
      agentType: resolvedAgentType,
      agentRoutingMode,
      delegationReason,
      delegationShouldSwitch,
      delegationSource,
      policyVersion,
      taskAppendix,
      deterministicGates,
      keepaliveEnabled,
      stateCommentId: stateResult.commentId || 0,
      state,
      forceRetry: Boolean(forceRetry),
      hasConflict: conflictResult.hasConflict,
      conflictSource: conflictResult.primarySource || null,
      conflictFiles: conflictResult.files || [],
      roundsWithoutTaskCompletion,
      // Rate limit status for monitoring
      rateLimitStatus,
      // Scope compliance for mechanical enforcement
      scopeCompliance,
    };
  } catch (error) {
    const rateLimitMessage = [error?.message, error?.response?.data?.message]
      .filter(Boolean)
      .join(' ');
    const rateLimitRemaining = toNumber(error?.response?.headers?.['x-ratelimit-remaining'], NaN);
    const rateLimitHit = hasRateLimitSignal(rateLimitMessage)
      || (error?.status === 403 && rateLimitRemaining === 0);
    if (rateLimitHit) {
      if (core) core.warning('Keepalive loop hit GitHub API rate limit; deferring.');
      return {
        prNumber,
        prRef: '',
        headSha: '',
        action: 'defer',
        reason: 'api-rate-limit',
        promptMode: 'normal',
        promptFile: PROMPT_ROUTES.normal.file,
        gateConclusion: '',
        config: {},
        iteration: 0,
        maxIterations: 0,
        failureThreshold: 0,
        checkboxCounts: { total: 0, unchecked: 0 },
        hasAgentLabel: false,
        hasHighPrivilege: false,
        agentType: '',
        taskAppendix: '',
        keepaliveEnabled: false,
        stateCommentId: 0,
        state: {},
        forceRetry: Boolean(forceRetry),
        hasConflict: false,
        conflictSource: null,
        conflictFiles: [],
        roundsWithoutTaskCompletion: 0,
      };
    }
    throw error;
  } finally {
    cache?.emitMetrics?.();
  }
}

async function updateKeepaliveLoopSummary({ github: rawGithub, context, core, inputs }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, task: KEEPALIVE_TASK });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const cache = getGithubApiCache({ github, core });
  if (cache?.invalidateForWebhook) {
    cache.invalidateForWebhook({
      eventName: context?.eventName,
      payload: context?.payload,
      owner: context?.repo?.owner,
      repo: context?.repo?.repo,
    });
  }
  try {
    const prNumber = Number(inputs.prNumber || inputs.pr_number || 0);
    if (!Number.isFinite(prNumber) || prNumber <= 0) {
      if (core) core.info('No PR number available for summary update.');
      return;
    }

    const gateConclusion = normalise(inputs.gateConclusion || inputs.gate_conclusion);
    let action = normalise(inputs.action);
    if (action === 'review') {
      action = 'run';
    }
    let reason = normalise(inputs.reason);
    if (action === 'wait' && reason === 'state-unreadable') {
      core?.warning?.(
        `Skipping keepalive summary update for PR #${prNumber}: state was unreadable; writing no state.`,
      );
      return { action: 'wait', reason: 'state-unreadable', stateWritten: false };
    }
    const tasksTotalInput = inputs.tasksTotal ?? inputs.tasks_total;
    const tasksUncheckedInput = inputs.tasksUnchecked ?? inputs.tasks_unchecked;
    const keepaliveEnabledInput = inputs.keepaliveEnabled ?? inputs.keepalive_enabled;
    const autofixEnabledInput = inputs.autofixEnabled ?? inputs.autofix_enabled;
    const iterationInput = inputs.iteration;
    const maxIterationsInput = inputs.maxIterations ?? inputs.max_iterations;
    const failureThresholdInput = inputs.failureThreshold ?? inputs.failure_threshold;
    const roundsWithoutTaskCompletionInput =
      inputs.roundsWithoutTaskCompletion ?? inputs.rounds_without_task_completion;
    const agentType = normalise(inputs.agent_type ?? inputs.agentType) || _defaultAgent;
    const runResult = normalise(inputs.runResult || inputs.run_result);
    const agentExecutionStartedInput =
      inputs.agent_execution_started ?? inputs.agentExecutionStarted;
    const agentExecutionStarted =
      agentExecutionStartedInput === undefined || agentExecutionStartedInput === ''
        ? null
        : toBool(agentExecutionStartedInput, false);
    const authorityOwnerAttempt = normalise(
      inputs.authority_owner_attempt ?? inputs.authorityOwnerAttempt,
    );
    const stateTrace = normalise(inputs.trace || inputs.keepalive_trace || '');

    // Delegation policy inputs (from evaluate step when agent:auto is active)
    const delegationReason = normalise(inputs.delegation_reason ?? inputs.delegationReason);
    const delegationShouldSwitch = toBool(inputs.delegation_should_switch ?? inputs.delegationShouldSwitch, false);
    const delegationSource = normalise(inputs.delegation_source ?? inputs.delegationSource);
    const policyVersion = normalise(inputs.policy_version ?? inputs.policyVersion);
    const agentRoutingMode = normalise(inputs.agent_routing_mode ?? inputs.agentRoutingMode);
    // Consumers merge a tasks-complete PR through Gate Followups' guarded-merge, which reads
    // `automerge`. Workflows has no reader of the label (the local closer merges its agent PRs),
    // so its keepalive loop passes false and the write is skipped (docs/ops/LOCAL_LANES.md).
    const applyAutomergeLabel = toBool(
      inputs.apply_automerge_label ?? inputs.applyAutomergeLabel,
      true,
    );

    let loadedState;
    try {
      loadedState = await loadKeepaliveState({
        github,
        context,
        prNumber,
        trace: stateTrace,
      });
    } catch (error) {
      if (isKeepaliveStateReadError(error)) {
        core?.warning?.(
          `Keepalive state could not be read for PR #${prNumber} during summary update; ending round as wait (state-unreadable) without writing state: ${error.message}`,
        );
        return { action: 'wait', reason: 'state-unreadable', stateWritten: false };
      }
      throw error;
    }
    const {
      state: loadedPreviousState,
      commentId,
      commentAuthorLogin,
      commentAuthorType,
    } = loadedState;
    const previousState = normalizePersistedKeepaliveState(loadedPreviousState || {});
    const trustedSummaryAuthor = normalise(
      inputs.trusted_summary_author ?? inputs.trustedSummaryAuthor,
    ).toLowerCase();
    const existingSummaryAuthor = normalise(commentAuthorLogin).toLowerCase();
    const existingSummaryAuthorType = normalise(commentAuthorType).toLowerCase();
    const trustedSummaryAuthorType = expectedTrustedSummaryAuthorType(trustedSummaryAuthor);
    const migrateSummaryWriter = Boolean(
      commentId &&
      trustedSummaryAuthor &&
      (
        existingSummaryAuthor !== trustedSummaryAuthor ||
        existingSummaryAuthorType !== trustedSummaryAuthorType
      ),
    );
    if (migrateSummaryWriter) {
      core?.info?.(
        `Creating a trusted keepalive summary; existing writer ` +
        `${existingSummaryAuthor || 'unknown'} is not ${trustedSummaryAuthor}; migrating known state.`,
      );
    }

    const hasTasksTotalInput = tasksTotalInput !== undefined && tasksTotalInput !== '';
    const hasTasksUncheckedInput = tasksUncheckedInput !== undefined && tasksUncheckedInput !== '';
    const hasIterationInput = iterationInput !== undefined && iterationInput !== '';
    const hasMaxIterationsInput = maxIterationsInput !== undefined && maxIterationsInput !== '';
    const hasFailureThresholdInput = failureThresholdInput !== undefined && failureThresholdInput !== '';
    const hasRoundsWithoutTaskCompletionInput =
      roundsWithoutTaskCompletionInput !== undefined && roundsWithoutTaskCompletionInput !== '';
    const hasKeepaliveEnabledInput = keepaliveEnabledInput !== undefined && keepaliveEnabledInput !== '';
    const hasAutofixEnabledInput = autofixEnabledInput !== undefined && autofixEnabledInput !== '';

    let tasksTotal = hasTasksTotalInput
      ? toNumber(tasksTotalInput, 0)
      : toNumber(previousState?.tasks?.total, 0);
    let tasksUnchecked = hasTasksUncheckedInput
      ? toNumber(tasksUncheckedInput, 0)
      : toNumber(previousState?.tasks?.unchecked, 0);
    const keepaliveEnabledFallback = toBool(
      previousState?.keepalive_enabled ??
        previousState?.keepaliveEnabled ??
        previousState?.keepalive,
      Boolean(previousState?.running),
    );
    const keepaliveEnabled = hasKeepaliveEnabledInput
      ? toBool(keepaliveEnabledInput, keepaliveEnabledFallback)
      : keepaliveEnabledFallback;
    const autofixEnabledFallback = toBool(
      previousState?.autofix_enabled ?? previousState?.autofixEnabled ?? previousState?.autofix,
      false,
    );
    const autofixEnabled = hasAutofixEnabledInput
      ? toBool(autofixEnabledInput, autofixEnabledFallback)
      : autofixEnabledFallback;
    const iteration = hasIterationInput
      ? toNumber(iterationInput, 0)
      : toNumber(previousState?.iteration, 0);
    const maxIterations = hasMaxIterationsInput
      ? toNumber(maxIterationsInput, 0)
      : toNumber(previousState?.max_iterations, 0);
    const failureThreshold = Math.max(
      1,
      hasFailureThresholdInput
        ? toNumber(failureThresholdInput, 3)
        : toNumber(previousState?.failure_threshold, 3),
    );
    // Resolve force_retry early — needed by the live-recount and zero-activity blocks.
    const isForceRetry = toBool(inputs.force_retry ?? inputs.forceRetry, false);
    const previousRecoveryLease =
      previousState?.recovery_lease && typeof previousState.recovery_lease === 'object'
        ? { ...previousState.recovery_lease }
        : {};

    let roundsWithoutTaskCompletion = hasRoundsWithoutTaskCompletionInput
      ? toNumber(roundsWithoutTaskCompletionInput, 0)
      : toNumber(previousState?.rounds_without_task_completion, 0);

    // Agent output details (agent-agnostic, with backwards-compat fallback to codex_ names)
    const agentExitCode = normalise(inputs.agent_exit_code ?? inputs.agentExitCode ?? inputs.codex_exit_code ?? inputs.codexExitCode);
    const agentChangesMade = normalise(inputs.agent_changes_made ?? inputs.agentChangesMade ?? inputs.codex_changes_made ?? inputs.codexChangesMade);
    const agentCommitSha = normalise(inputs.agent_commit_sha ?? inputs.agentCommitSha ?? inputs.codex_commit_sha ?? inputs.codexCommitSha);
    const agentFilesChanged = toNumber(inputs.agent_files_changed ?? inputs.agentFilesChanged ?? inputs.codex_files_changed ?? inputs.codexFilesChanged, 0);
    const agentSummary = normalise(inputs.agent_summary ?? inputs.agentSummary ?? inputs.codex_summary ?? inputs.codexSummary);
    const runUrl = normalise(inputs.run_url ?? inputs.runUrl);
    const promptModeInput = normalise(inputs.prompt_mode ?? inputs.promptMode);
    const promptFileInput = normalise(inputs.prompt_file ?? inputs.promptFile);
    const promptScenarioInput = normalise(inputs.prompt_scenario ?? inputs.promptScenario);
    const promptRoute = resolvePromptRouting({
      scenario: promptScenarioInput,
      mode: promptModeInput,
      action,
      reason,
    });
    const promptMode = promptModeInput || promptRoute.mode;
    const promptFile = promptFileInput || promptRoute.file;

    // LLM task analysis details
    const llmProvider = normalise(inputs.llm_provider ?? inputs.llmProvider);
    const llmModel = normalise(inputs.llm_model ?? inputs.llmModel);
    const llmConfidence = toNumber(inputs.llm_confidence ?? inputs.llmConfidence, 0);
    const llmAnalysisRun = toBool(inputs.llm_analysis_run ?? inputs.llmAnalysisRun, false);

    // Quality metrics for BS detection and evidence-based decisions
    const llmRawConfidence = toNumber(inputs.llm_raw_confidence ?? inputs.llmRawConfidence, llmConfidence);
    const llmConfidenceAdjusted = toBool(inputs.llm_confidence_adjusted ?? inputs.llmConfidenceAdjusted, false);
    const llmQualityWarnings = normalise(inputs.llm_quality_warnings ?? inputs.llmQualityWarnings);
    const sessionDataQuality = normalise(inputs.session_data_quality ?? inputs.sessionDataQuality);
    const sessionEffortScore = toNumber(inputs.session_effort_score ?? inputs.sessionEffortScore, 0);
    const analysisTextLength = toNumber(inputs.analysis_text_length ?? inputs.analysisTextLength, 0);

    const labels = await fetchPrLabels({ github, context, prNumber, core });
    const timeoutRepoVariables = await fetchRepoVariables({
      github,
      context,
      core,
      names: TIMEOUT_VARIABLE_NAMES,
    });
    const timeoutInputs = resolveTimeoutInputs({ inputs, context });
    const timeoutConfig = parseTimeoutConfig({
      env: process.env,
      inputs: timeoutInputs,
      labels,
      variables: timeoutRepoVariables,
    });
    const elapsedMs = await resolveElapsedMs({ github, context, inputs, core });
    const timeoutWarningConfig = resolveTimeoutWarningConfig({
      inputs: timeoutInputs,
      env: process.env,
      variables: timeoutRepoVariables,
    });
    const timeoutStatus = buildTimeoutStatus({
      timeoutConfig,
      elapsedMs,
      ...timeoutWarningConfig,
    });

    const previousFailure = previousState?.failure || {};
    let prBody = '';
    let prHeadSha = '';
    if (github?.rest?.pulls?.get && context?.repo?.owner && context?.repo?.repo) {
      try {
        const fetchedPr = await fetchPullRequestCached({ github, context, prNumber, core });
        prBody = String(fetchedPr?.body || '');
        prHeadSha = normalise(fetchedPr?.head?.sha);
      } catch (error) {
        if (core) {
          core.info(`Failed to fetch PR body for task focus: ${error.message}`);
        }
      }
    }
    const resolvedHeadSha =
      normalise(inputs.head_sha ?? inputs.headSha) ||
      normalise(context?.payload?.pull_request?.head?.sha) ||
      normalise(context?.payload?.workflow_run?.head_sha) ||
      prHeadSha;
    const retryWorkflowId = normalise(
      inputs.retry_workflow_id ?? inputs.retryWorkflowId,
    ) || defaultKeepaliveRetryWorkflowId();
    const recoveryText = buildKeepaliveRecoveryText(normaliseKeepaliveTopology(retryWorkflowId));
    const pauseClearEventsText = recoveryText.pauseClearEvents;
    const manualRetryInstruction = recoveryText.immediateRetryBullet;
    // Revalidate a stop immediately before publishing completion/merge routing.
    // The evaluated head or live source issue can change before this job runs.
    if (toBool(inputs.deterministic_gates_enabled, false) && action === 'stop' && reason === 'tasks-complete') {
      const { data: livePr } = await github.rest.pulls.get({ ...context.repo, pull_number: prNumber });
      const gates = await acceptanceGatePlan({ github, context, pr: livePr, state: previousState });
      if (!gates.complete) {
        action = 'wait';
        reason = 'deterministic-gates-pending';
        await github.rest.pulls.update({
          ...context.repo, pull_number: prNumber, body: renderDeterministicGates(livePr.body || '', gates),
        });
      }
    }
    const focusSections = prBody ? parseKeepaliveChecklistSections(prBody) : {};
    const focusItems = extractChecklistItems(focusSections.tasks || focusSections.acceptance || '');
    const focusUnchecked = focusItems.filter((item) => !item.checked);
    const currentFocus = normaliseTaskText(previousState?.current_focus || '');
    const fallbackFocus = focusUnchecked[0]?.text || '';

    // Re-count checkboxes from the LIVE PR body (after autoReconcile has run).
    // The evaluate step's task counts are stale — they were captured before the
    // agent ran and before autoReconcile updated the PR body.  By re-counting
    // here we correctly credit work done this round.
    if (prBody) {
      const liveCombined = [focusSections.tasks, focusSections.acceptance]
        .filter(Boolean)
        .join('\n');
      const liveCounts = toActionableChecklistCounts(liveCombined);
      const staleTotal = tasksTotal;
      const staleUnchecked = tasksUnchecked;
      tasksTotal = liveCounts.total;
      tasksUnchecked = liveCounts.unchecked;
      if (staleTotal !== tasksTotal || staleUnchecked !== tasksUnchecked) {
        core?.info?.(
          `[summary] Re-counted actionable checkboxes from live PR body: ` +
          `total ${staleTotal}→${tasksTotal}, unchecked ${staleUnchecked}→${tasksUnchecked}`,
        );
      }
    }

    // A reviewer can add work after evaluation but before this live re-count.
    // Do not publish a stale success or add automerge while that work is visible.
    if (action === 'stop' && reason === 'tasks-complete' && tasksUnchecked > 0) {
      action = 'wait';
      reason = 'tasks-changed';
      core?.info?.('Visible tasks changed after evaluation; keepalive must re-evaluate.');
    }

    // The root merger selects by this label, so a previous completion must not
    // authorize a merge after visible work reopens, regardless of current action.
    if (prBody && tasksUnchecked > 0 && labels.some((label) => label.toLowerCase() === 'automerge')) {
      try {
        await github.rest.issues.removeLabel({
          owner: context.repo.owner,
          repo: context.repo.repo,
          issue_number: prNumber,
          name: 'automerge',
        });
        core?.info?.('Removed stale automerge authorization while visible tasks remain.');
      } catch (error) {
        if (error?.status !== 404) throw error;
      }
    }

    // Recalculate rounds_without_task_completion using live checkbox counts.
    // The evaluate step calculated this counter before autoReconcile ran, so it
    // may incorrectly show "no progress" even though autoReconcile just checked
    // tasks off.  Re-derive the counter here with the authoritative counts.
    // When force_retry is active, honour the evaluate-step's reset to 0 and
    // do not overwrite it — the human explicitly wants a fresh start.
    if (isForceRetry) {
      if (roundsWithoutTaskCompletion !== 0) {
        core?.info?.(
          `[summary] force_retry active — keeping rounds_without_task_completion at 0 ` +
          `(was ${roundsWithoutTaskCompletion})`,
        );
        roundsWithoutTaskCompletion = 0;
      }
    } else {
      const prevTasks = previousState?.tasks || {};
      const prevUncheckedForCounter = toNumber(prevTasks.unchecked, tasksUnchecked);
      const liveCompletionDelta = prevUncheckedForCounter - tasksUnchecked;
      const liveTasksCompletedSinceLastRound =
        liveCompletionDelta > 0 ? liveCompletionDelta : 0;
      const prevRounds = toNumber(previousState?.rounds_without_task_completion, 0);
      const agentRoundFinished =
        AGENT_EXECUTION_ACTIONS.has(action) &&
        runResult &&
        !['skipped', 'cancelled'].includes(runResult);
      const recalculated = liveTasksCompletedSinceLastRound > 0
        ? 0
        : agentRoundFinished
          ? prevRounds + (toNumber(previousState?.iteration ?? iteration, 0) > 0 ? 1 : 0)
          : prevRounds;
      if (recalculated !== roundsWithoutTaskCompletion) {
        core?.info?.(
          `[summary] Recalculated rounds_without_task_completion from live counts: ` +
          `${roundsWithoutTaskCompletion}→${recalculated} (liveDelta=${liveCompletionDelta})`,
        );
        roundsWithoutTaskCompletion = recalculated;
      }
    }

    // Use the iteration from the CURRENT persisted state, not the stale value from evaluate.
    // This prevents race conditions where another run updated state between evaluate and summary.
    const currentIteration = toNumber(previousState?.iteration ?? iteration, 0);
    let nextIteration = currentIteration;
    let failure = { ...previousFailure };
    const forcedLeaseExecutedAgentEarly =
      AGENT_EXECUTION_ACTIONS.has(action) &&
      (agentExecutionStarted === null ? true : agentExecutionStarted) &&
      Boolean(runResult) &&
      !['skipped', 'cancelled'].includes(runResult);
    const forcedLeaseDeferred = Boolean(
      isForceRetry &&
      previousRecoveryLease.status === 'issued' &&
      !forcedLeaseExecutedAgentEarly,
    );
    const failurePauseOnSummary = resolveAgentRunFailurePause({
      failure: previousFailure,
      failureThreshold,
      forceRetry: isForceRetry,
      headSha: resolvedHeadSha,
      previousHeadSha: previousState?.head_sha || previousState?.deterministic_gates?.head_sha || '',
      agentType,
      previousAgent: previousState?.current_agent,
      recoveryLease: previousRecoveryLease,
      action,
      forcedLeaseDeferred,
    });
    if (failurePauseOnSummary.clearsFailureCounter) {
      failure = {};
      if (core && failurePauseOnSummary.count >= failurePauseOnSummary.threshold) {
        core.info('Failure-threshold pause released; clearing stored agent-run-failed counter.');
      }
    }
    // Stop conditions:
    // - tasks-complete: SUCCESS, don't need needs-human label
    // - no-checklists: neutral, agent has nothing to do
    // - max-iterations: possible issue, MAY need attention
    // - agent-run-failed-repeat: definite issue, needs attention
    const isSuccessStop = reason === 'tasks-complete';
    const isNeutralStop = reason === 'no-checklists' || reason === 'keepalive-disabled';
    let stop = action === 'stop' && !isSuccessStop && !isNeutralStop;
    let summaryReason = reason || action || 'unknown';
    const baseReason = summaryReason;
    const transientDetails = classifyFailureDetails({
      action,
      runResult,
      summaryReason,
      agentExitCode,
      agentSummary,
    });
    const runFailed =
      action === 'run' &&
      runResult &&
      !['success', 'skipped', 'cancelled'].includes(runResult);
    const isTransientFailure =
      runFailed && transientDetails.category === ERROR_CATEGORIES.transient;
    const waitLikeAction = action === 'wait' || action === 'defer';
    const waitIsTransientReason = [
      'gate-pending',
      'missing-agent-label',
      'gate-cancelled',
      'gate-cancelled-rate-limit',
      'rate-limit-exhausted',
    ].includes(baseReason);
    const isTransientWait =
      waitLikeAction &&
      (transientDetails.category === ERROR_CATEGORIES.transient || waitIsTransientReason);

    // Task reconciliation: detect when agent made changes but didn't update checkboxes
    const previousTasks = previousState?.tasks || {};
    const previousUnchecked = toNumber(previousTasks.unchecked, tasksUnchecked);
    const tasksCompletedThisRound = previousUnchecked - tasksUnchecked;
    const madeChangesButNoTasksChecked =
      action === 'run' &&
      runResult === 'success' &&
      agentChangesMade === 'true' &&
      agentFilesChanged > 0 &&
      tasksTotal > 0 &&
      tasksCompletedThisRound <= 0;

    if (action === 'run' || action === 'fix') {
      if (runResult === 'success') {
        nextIteration = currentIteration + 1;
        failure = {};
      } else if (runResult) {
        // If the job was skipped/cancelled, it usually means the workflow condition
        // prevented execution (e.g. gate not ready, label missing, concurrency).
        // Don't treat this as an agent failure.
        const preserveDeferredThresholdPause =
          forcedLeaseDeferred &&
          normalise(failure.reason) === 'agent-run-failed' &&
          toNumber(failure.count, 0) >= failureThreshold;
        if (runResult === 'skipped') {
          if (!preserveDeferredThresholdPause) {
            failure = {};
          }
          summaryReason = 'agent-run-skipped';
        } else if (runResult === 'cancelled') {
          if (!preserveDeferredThresholdPause) {
            failure = {};
          }
          summaryReason = 'agent-run-cancelled';
        } else if (isTransientFailure) {
          if (!preserveDeferredThresholdPause) {
            failure = {};
          }
          summaryReason = 'agent-run-transient';
        } else {
          const same = failure.reason === 'agent-run-failed';
          const count = same ? toNumber(failure.count, 0) + 1 : 1;
          failure = {
            reason: 'agent-run-failed',
            count,
            ...(resolvedHeadSha ? { head_sha: resolvedHeadSha } : {}),
            ...(agentType ? { agent: agentType } : {}),
          };
          if (count >= failureThreshold) {
            stop = true;
            summaryReason = 'agent-run-failed-repeat';
          } else {
            summaryReason = 'agent-run-failed';
          }
        }
      }
    } else if (action === 'stop') {
      // Differentiate between terminal states:
      // - tasks-complete: Success! Clear failure state
      // - no-checklists / keepalive-disabled: Neutral, nothing to do
      // - max-iterations: Could be a problem, count as failure
      if (isSuccessStop) {
        // Tasks complete is success, clear any failure state
        failure = {};
      } else if (isNeutralStop) {
        // Neutral states don't need failure tracking
        failure = {};
      } else {
        // max-iterations type stops should count as potential issues
        const sameReason = failure.reason && failure.reason === summaryReason;
        const count = sameReason ? toNumber(failure.count, 0) + 1 : 1;
        failure = { reason: summaryReason, count };
        if (count >= failureThreshold) {
          summaryReason = `${summaryReason}-repeat`;
        }
      }
    } else if (waitLikeAction) {
      // Wait states are NOT failures - they're transient conditions
      // Don't increment failure counter for: gate-pending, gate-not-success, missing-agent-label
      // These are expected states that will resolve on their own
      // Check if this is a transient error (from error classification)
      const preserveAgentRunFailure =
        normalise(failure.reason) === 'agent-run-failed' && toNumber(failure.count, 0) > 0;
      if (isTransientWait) {
        if (!preserveAgentRunFailure) {
          failure = {};
        }
        summaryReason = `${summaryReason}-transient`;
      } else if (failure.reason && !failure.reason.startsWith('gate-') && failure.reason !== 'missing-agent-label') {
        // Keep the failure from a previous real failure (like agent-run-failed)
        // but don't increment for wait states
      } else {
        // Clear failure state for transient wait conditions
        failure = {};
      }
    }

    if (normalise(failure.reason) === 'agent-run-failed' && toNumber(failure.count, 0) > 0) {
      const baselineHeadSha =
        normalise(failure.head_sha) ||
        normalise(previousState?.head_sha) ||
        normalise(previousState?.deterministic_gates?.head_sha) ||
        resolvedHeadSha;
      const baselineAgent =
        normalise(failure.agent) ||
        normalise(previousState?.current_agent) ||
        agentType;
      failure = {
        ...failure,
        ...(baselineHeadSha ? { head_sha: baselineHeadSha } : {}),
        ...(baselineAgent ? { agent: baselineAgent } : {}),
      };
    }

    const failureDetails = classifyFailureDetails({
      action,
      runResult,
      summaryReason,
      agentExitCode,
      agentSummary,
    });
    const errorCategory = failureDetails.category;
    const errorType = failureDetails.type;
    const errorRecovery = failureDetails.recovery;
    const previousAttention = previousState?.attention && typeof previousState.attention === 'object'
      ? previousState.attention
      : {};
    const previousAuthorityChallenge =
      previousAttention.owner === 'automation' &&
      previousAttention.disposition === 'challenge-due';
    const authorityChallengeFingerprint = normalise(
      inputs.authority_challenge_fingerprint ?? inputs.authorityChallengeFingerprint,
    );
    let authorityChallengeClaim = {};
    const rawAuthorityChallengeClaim = normalise(
      inputs.authority_challenge_claim ?? inputs.authorityChallengeClaim,
    );
    if (rawAuthorityChallengeClaim && rawAuthorityChallengeClaim.length <= 2048) {
      try {
        const parsed = JSON.parse(rawAuthorityChallengeClaim);
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
          authorityChallengeClaim = parsed;
        }
      } catch {
        // A malformed or manually crafted claim is deliberately untrusted.
      }
    }
    const authorityChallengeClaimVerified = verifyAuthorityChallengeClaim({
      signingKey: inputs.authority_challenge_signing_key,
      signature: authorityChallengeClaim.signature,
      repository: `${context.repo.owner}/${context.repo.repo}`,
      prNumber,
      boundaryFingerprint: authorityChallengeFingerprint,
      generation: authorityChallengeClaim.generation,
      dueAt: authorityChallengeClaim.due_at,
      expiresAt: authorityChallengeClaim.expires_at,
      headSha: inputs.head_sha ?? inputs.headSha,
      nonce: authorityChallengeClaim.nonce,
      sweepRunId: authorityChallengeClaim.sweep_run_id,
      sweepRunAttempt: authorityChallengeClaim.sweep_run_attempt,
    });
    const authorityChallengeProvenanceMatches =
      previousAuthorityChallenge &&
      Boolean(authorityChallengeFingerprint) &&
      authorityChallengeClaimVerified &&
      authorityChallengeFingerprint === previousAttention.boundary_fingerprint &&
      authorityChallengeClaim.generation === previousAttention.generation &&
      authorityChallengeClaim.due_at === previousAttention.challenge_due_at &&
      authorityChallengeClaim.expires_at === previousAttention.expires_at &&
      authorityChallengeClaim.head_sha === (inputs.head_sha ?? inputs.headSha);
    const authorityEvidence = buildAuthorityChallengeEvidence({
      agentSummary,
      summaryReason,
      agentType,
      operation: action,
    });
    const escalationRequired =
      ((action === 'run' || action === 'fix') && runResult && runResult !== 'success' && errorCategory !== ERROR_CATEGORIES.transient) ||
      (action === 'stop' && !isSuccessStop && !isNeutralStop && errorCategory !== ERROR_CATEGORIES.transient);
    const authorityChallengeProjection =
      authorityChallengeProvenanceMatches &&
      escalationRequired &&
      errorCategory === ERROR_CATEGORIES.auth &&
      agentExecutionStarted === true &&
      Boolean(authorityEvidence.fingerprint) &&
      authorityEvidence.actionable &&
      authorityEvidence.fingerprint === authorityChallengeFingerprint;
    const pendingAuthorityClaim = authorityChallengeProjection ? {
      generation: authorityChallengeClaim.generation,
      boundary_fingerprint: authorityChallengeFingerprint,
      due_at: authorityChallengeClaim.due_at,
      expires_at: authorityChallengeClaim.expires_at,
      head_sha: authorityChallengeClaim.head_sha,
      nonce: authorityChallengeClaim.nonce,
      sweep_run_id: authorityChallengeClaim.sweep_run_id,
      sweep_run_attempt: authorityChallengeClaim.sweep_run_attempt,
    } : null;
    let authorityChallengeConfirmed = false;
    let escalationDisposition = selectEscalationDisposition({
      required: escalationRequired || stop,
      errorCategory,
      summaryReason,
      authorityChallengeConfirmed: authorityChallengeProjection,
    });
    const recoveryLeaseReason = stop
      ? normalise(summaryReason).replace(/-repeat$/, '')
      : '';
    const recoveryLeaseKey = recoveryLeaseReason
      ? `${recoveryLeaseReason}:max-iterations=${maxIterations}`
      : '';
    const recoveryLeaseMatches =
      Boolean(recoveryLeaseKey) && normalise(previousRecoveryLease.key) === recoveryLeaseKey;
    const recoveryLeaseAlreadyIssued =
      recoveryLeaseMatches && ['issued', 'consumed'].includes(previousRecoveryLease.status);
    const shouldIssueTerminalRecoveryLease =
      stop &&
      escalationDisposition === 'automation-retry' &&
      !isForceRetry &&
      !recoveryLeaseAlreadyIssued;
    const deferredFailureLeaseKey = `agent-run-failed:max-iterations=${maxIterations}`;
    const deferredFailureLeaseRetryReason =
      baseReason === 'failure-threshold' ||
      (baseReason === 'gate-cancelled-transient' &&
        tasksUnchecked > 0 &&
        failurePauseOnSummary.atThreshold);
    const shouldRetryDeferredFailureLease =
      !isForceRetry &&
      !previousAuthorityChallenge &&
      action === 'wait' &&
      deferredFailureLeaseRetryReason &&
      normalise(failure.reason) === 'agent-run-failed' &&
      toNumber(failure.count, 0) >= failureThreshold &&
      previousRecoveryLease.status === 'deferred' &&
      normalise(previousRecoveryLease.reason) === 'agent-run-failed' &&
      normalise(previousRecoveryLease.key) === deferredFailureLeaseKey;
    let hardHumanLabelApplied = false;
    const tasksComplete = Math.max(0, tasksTotal - tasksUnchecked);
    const allTasksComplete = tasksUnchecked === 0 && tasksTotal > 0;
    const previousCompleteGateFailureRounds = toNumber(previousState?.complete_gate_failure_rounds, 0);
    const completeGateFailureMax = Math.max(
      1,
      toNumber(
        inputs.completeGateFailureRoundsMax ??
          inputs.complete_gate_failure_rounds_max ??
          previousState?.complete_gate_failure_rounds_max,
        3,
      ),
    );
    // Increment the complete-gate-failure counter whenever the gate has
    // *actually* failed (conclusion === 'failure'), regardless of the chosen
    // action.  Transient non-failure states (cancelled, pending) preserve the
    // counter without incrementing, so infrastructure noise doesn't reset
    // progress toward the stop threshold but also doesn't advance it.
    const isAgentExecution = AGENT_EXECUTION_ACTIONS.has(action);
    const gateActuallyFailed = gateConclusion === 'failure';
    const completeGateFailureRounds =
      allTasksComplete && gateActuallyFailed
        ? previousCompleteGateFailureRounds + 1
        : allTasksComplete && gateConclusion && gateConclusion !== 'success'
          ? previousCompleteGateFailureRounds // preserve count for non-success, don't increment
          : 0;
    // Track consecutive fix rounds: increment when action is 'fix', reset only
    // on non-wait actions.  Wait/skip/defer are transient and should not reset
    // the fix counter — the previous fix attempt is still the most recent work.
    const previousFixRounds = toNumber(previousState?.consecutive_fix_rounds, 0);
    const consecutiveFixRounds = action === 'fix'
      ? previousFixRounds + 1
      : isAgentExecution
        ? 0  // Reset on non-fix agent execution (run/conflict)
        : previousFixRounds;  // Preserve on wait/skip/stop/defer

    // When force_retry was active (user added agent:retry), reset the zero-activity
    // counter so the agent gets a clean slate — same intent as the evaluate-step reset.
    const previousZeroActivityRounds = isForceRetry
      ? 0
      : toNumber(previousState?.consecutive_zero_activity_rounds, 0);
    const previousTasksTotal = toNumber(previousTasks.total, tasksTotal);
    const previousTasksUnchecked = toNumber(previousTasks.unchecked, tasksUnchecked);
    const totalsStable = previousTasksTotal === tasksTotal;
    const checklistChanged = previousTasksTotal !== tasksTotal || previousTasksUnchecked !== tasksUnchecked;
    // Clamp to zero: tasksCompletedThisRound can be negative when new tasks are added,
    // tasks are re-opened (unchecked), or task parsing changes between iterations.
    // Negative deltas should not be treated as activity for zero-activity detection.
    const zeroActivityTaskDelta = totalsStable ? Math.max(0, tasksCompletedThisRound) : 0;
    const actionRunsAgent = AGENT_EXECUTION_ACTIONS.has(action);
    const agentRoundRan = agentRoundRanForZeroActivity({
      action,
      runResult,
      agentExecutionStarted,
    });
    const zeroActivityCandidate =
      agentRoundRan &&
      currentIteration > 0 &&
      agentFilesChanged === 0 &&
      zeroActivityTaskDelta === 0 &&
      !checklistChanged;
    const consecutiveZeroActivityRounds = zeroActivityCandidate
      ? previousZeroActivityRounds + 1
      : agentRoundRan
        ? 0
        : previousZeroActivityRounds;
    let consecutiveDispatchRefusals = toNumber(previousState?.consecutive_dispatch_refusals, 0);
    let lastDispatchRefusalAt = normalise(previousState?.last_dispatch_refusal_at);
    let dispatchRefusalHeadSha =
      normalise(previousState?.dispatch_refusal_head_sha) || normalise(previousState?.head_sha);
    let dispatchRefusalAgent =
      normalise(previousState?.dispatch_refusal_agent) || normalise(previousState?.current_agent);
    const dispatchRefusalPause = evaluateDispatchRefusalStop(previousState || {}, {
      headSha: resolvedHeadSha,
      agentType,
    });
    const refusedThisRound = isDispatchRefusalRound({ action, runResult, agentExecutionStarted });
    // Waiting rounds report the implementing agent, so only a dispatched round shows a real change
    // of agent; otherwise one Gate wait would erase the refusals of an independent verifier.
    const agentWasDispatched = refusedThisRound || agentExecutionStarted === true;
    if (dispatchRefusalPause.headChanged || (dispatchRefusalPause.agentChanged && agentWasDispatched)) {
      consecutiveDispatchRefusals = 0;
      lastDispatchRefusalAt = '';
      dispatchRefusalHeadSha = '';
      dispatchRefusalAgent = '';
    } else if (refusedThisRound) {
      consecutiveDispatchRefusals += 1;
      lastDispatchRefusalAt = new Date().toISOString();
      dispatchRefusalHeadSha = normalise(resolvedHeadSha);
      dispatchRefusalAgent = normalise(agentType);
    } else if (agentRoundRan) {
      consecutiveDispatchRefusals = 0;
      lastDispatchRefusalAt = '';
      dispatchRefusalHeadSha = '';
      dispatchRefusalAgent = '';
    }
    const dispatchRefusalClearAt =
      lastDispatchRefusalAt
        ? new Date(Date.parse(lastDispatchRefusalAt) + DISPATCH_REFUSAL_CLEAR_MS).toISOString()
        : '';
    const metricsIteration = actionRunsAgent ? currentIteration + 1 : currentIteration;
    const durationMs = resolveDurationMs({
      durationMs: toOptionalNumber(inputs.duration_ms ?? inputs.durationMs),
      startTs: toOptionalNumber(inputs.start_ts ?? inputs.startTs),
    });
    const capabilityBundles = parseCapabilityBundlesInput(
      inputs.capability_bundles_json ?? inputs.capabilityBundlesJson,
    );
    const metricsRecord = buildMetricsRecord({
      prNumber,
      iteration: metricsIteration,
      action,
      errorCategory,
      durationMs,
      tasksTotal,
      tasksComplete,
      capabilityBundles,
    });
    emitMetricsRecord({ core, record: metricsRecord });
    await appendMetricsRecord({
      core,
      record: metricsRecord,
      metricsPath: resolveMetricsPath(inputs),
    });

    const hasExistingLoopState = commentId > 0 || Object.keys(previousState || {}).length > 0;
    const shouldSuppressMissingAgentComment =
      action === 'wait' &&
      baseReason === 'missing-agent-label' &&
      !keepaliveEnabled &&
      !hasExistingLoopState;
    if (shouldSuppressMissingAgentComment) {
      core?.info?.(
        'No agent label and no existing keepalive state; emitted metrics only and skipped PR comments.',
      );
      core?.setOutput?.('comment_suppressed', 'true');
      return;
    }

    // Capitalize agent name for display
    const agentDisplayName = agentType.charAt(0).toUpperCase() + agentType.slice(1);

    // Determine if we're in extended mode (past max_iterations but still productive)
    const inExtendedMode = nextIteration > maxIterations && maxIterations > 0;
    const extendedCount = inExtendedMode ? nextIteration - maxIterations : 0;
    const iterationDisplay = inExtendedMode
      ? `**${maxIterations}+${extendedCount}** 🚀 extended`
      : `${nextIteration}/${maxIterations || '∞'}`;

    const dispositionLabel = (() => {
      if (action === 'defer') {
        return 'deferred (transient)';
      }
      if (action === 'wait') {
        return isTransientWait ? 'skipped (transient)' : 'skipped (failure)';
      }
      if (action === 'skip') {
        return 'skipped';
      }
      return '';
    })();
    const actionReason = waitLikeAction
      ? (baseReason || summaryReason)
      : (summaryReason || baseReason);

    const summaryLines = [
      '<!-- keepalive-loop-summary -->',
      `## 🤖 Keepalive Loop Status`,
      '',
      `**PR #${prNumber}** | Agent: **${agentDisplayName}** | Iteration ${iterationDisplay}`,
      '',
      '### Current State',
      `| Metric | Value |`,
      `|--------|-------|`,
      `| Iteration progress | ${maxIterations > 0
        ? inExtendedMode
          ? `${formatProgressBar(maxIterations, maxIterations)} ${maxIterations} base + ${extendedCount} extended = **${nextIteration}** total`
          : formatProgressBar(nextIteration, maxIterations)
        : 'n/a (unbounded)'
      } |`,
      `| Action | ${action || 'unknown'} (${actionReason || 'n/a'}) |`,
      ...(dispositionLabel ? [`| Disposition | ${dispositionLabel} |`] : []),
      ...(allTasksComplete ? [`| Agent status | ✅ ALL TASKS COMPLETE |`] : runFailed ? [`| Agent status | ❌ AGENT FAILED |`] : []),
      `| Gate | ${gateConclusion || 'unknown'} |`,
      `| Tasks | ${tasksComplete}/${tasksTotal} complete |`,
      `| Zero-activity rounds | ${consecutiveZeroActivityRounds}/${ZERO_ACTIVITY_ROUND_THRESHOLD} |`,
      `| Dispatch refusals | ${consecutiveDispatchRefusals}/${DISPATCH_REFUSAL_ROUND_THRESHOLD} |`,
      ...(dispatchRefusalClearAt
        ? [`| Dispatch-refused clears | ${dispatchRefusalClearAt} or new head / other agent |`]
        : []),
      `| Timeout | ${formatTimeoutMinutes(timeoutStatus.resolvedMinutes)} min (${timeoutStatus.source || 'default'}) |`,
      `| Keepalive | ${keepaliveEnabled ? '✅ enabled' : '❌ disabled'} |`,
      `| Autofix | ${autofixEnabled ? '✅ enabled' : '❌ disabled'} |`,
    ];

    const timeoutUsage = formatTimeoutUsage({
      elapsedMs: timeoutStatus.elapsedMs,
      usageRatio: timeoutStatus.usageRatio,
      remainingMs: timeoutStatus.remainingMs,
    });
    if (timeoutUsage) {
      summaryLines.splice(summaryLines.length - 2, 0, `| Timeout usage | ${timeoutUsage} |`);
    }
    if (timeoutStatus.warning) {
      const timeoutWarning = formatTimeoutWarning(timeoutStatus.warning);
      const warningValue = timeoutWarning ? `⚠️ ${timeoutWarning}` : `⚠️ ${timeoutStatus.warning.remaining_minutes}m remaining`;
      summaryLines.splice(
        summaryLines.length - 2,
        0,
        `| Timeout warning | ${warningValue} |`,
      );
    }

    if (timeoutStatus.warning && core && typeof core.warning === 'function') {
      const percent = timeoutStatus.warning.percent ?? 0;
      const remaining = timeoutStatus.warning.remaining_minutes ?? 0;
      const reason = timeoutStatus.warning.reason === 'remaining' ? 'remaining threshold' : 'usage threshold';
      const thresholdParts = [];
      const thresholdPercent = timeoutStatus.warning.threshold_percent;
      const thresholdRemaining = timeoutStatus.warning.threshold_remaining_minutes;
      if (Number.isFinite(thresholdPercent)) {
        thresholdParts.push(`${thresholdPercent}% threshold`);
      }
      if (Number.isFinite(thresholdRemaining)) {
        thresholdParts.push(`${thresholdRemaining}m threshold`);
      }
      const thresholdSuffix = thresholdParts.length ? ` (thresholds: ${thresholdParts.join(', ')})` : '';
      core.warning(`Timeout warning (${reason}): ${percent}% consumed, ${remaining}m remaining${thresholdSuffix}.`);
    }

    // Add delegation info when in auto mode
    if (agentRoutingMode === 'auto' && delegationReason) {
      summaryLines.push(
        '',
        '### Agent Delegation (auto mode)',
        `| Field | Value |`,
        `|-------|-------|`,
        `| Selected agent | ${agentDisplayName} |`,
        `| Reason | ${delegationReason} |`,
      );
      if (delegationSource) {
        summaryLines.push(`| Delegation source | ${delegationSource} |`);
      }
      if (policyVersion) {
        summaryLines.push(`| Policy version | ${policyVersion} |`);
      }
      if (delegationShouldSwitch) {
        const prevAgent = previousState?.current_agent || 'unknown';
        summaryLines.push(`| Switch | ${prevAgent} → ${agentType} |`);
      }
      const switchCount = toNumber(previousState?.switch_count, 0) + (delegationShouldSwitch ? 1 : 0);
      if (switchCount > 0) {
        summaryLines.push(`| Total switches | ${switchCount} |`);
      }
    }

    // Add agent run details if we ran an agent
    if ((action === 'run' || action === 'fix') && runResult) {
      const runLinkText = runUrl ? ` ([view logs](${runUrl}))` : '';
      summaryLines.push('', `### Last ${agentDisplayName} Run${runLinkText}`);

      if (runResult === 'success') {
        const changesIcon = agentChangesMade === 'true' ? '✅' : '⚪';
        summaryLines.push(
          `| Result | Value |`,
          `|--------|-------|`,
          `| Status | ✅ Success |`,
          `| Changes | ${changesIcon} ${agentChangesMade === 'true' ? `${agentFilesChanged} file(s)` : 'No changes'} |`,
        );
        if (agentCommitSha) {
          summaryLines.push(`| Commit | [\`${agentCommitSha.slice(0, 7)}\`](../commit/${agentCommitSha}) |`);
        }
      } else if (runResult === 'skipped') {
        summaryLines.push(
          `| Result | Value |`,
          `|--------|-------|`,
          `| Status | ⏭️ Skipped |`,
          `| Reason | ${summaryReason || 'agent-run-skipped'} |`,
        );
        
        // Add restart instructions for skipped runs
        summaryLines.push('', ...recoveryText.skippedRetryLines);
      } else if (runResult === 'cancelled') {
        summaryLines.push(
          `| Result | Value |`,
          `|--------|-------|`,
          `| Status | 🚫 Cancelled |`,
          `| Reason | ${summaryReason || 'agent-run-cancelled'} |`,
        );
        
        // Add restart instructions for cancelled runs
        summaryLines.push('', ...recoveryText.cancelledRetryLines);
      } else {
        summaryLines.push(
          `| Result | Value |`,
          `|--------|-------|`,
          `| Status | ❌ AGENT FAILED |`,
          `| Reason | ${summaryReason || runResult || 'unknown'} |`,
          `| Exit code | ${agentExitCode || 'unknown'} |`,
          `| Failures | ${failure.count || 1}/${failureThreshold} before pause |`,
          `| Pause clears on | ${pauseClearEventsText} |`,
        );
        
        // Add restart instructions for failed runs
        summaryLines.push(
          '',
          '**To retry immediately:**',
          manualRetryInstruction,
          '',
          '_Ordinary Gate wakeups stay paused at the failure threshold until one of the pause-clear events above occurs._',
        );
      }

      // Add agent output summary if available
      if (agentSummary && agentSummary.length > 10) {
        const truncatedSummary = agentSummary.length > 300
          ? agentSummary.slice(0, 300) + '...'
          : agentSummary;
        summaryLines.push('', `**${agentDisplayName} output:**`, `> ${truncatedSummary}`);
      }

      // Task reconciliation warning: agent made changes but didn't check off tasks
      if (madeChangesButNoTasksChecked) {
        summaryLines.push(
          '',
          '### 📋 Task Reconciliation Needed',
          '',
          `⚠️ ${agentDisplayName} changed **${agentFilesChanged} file(s)** but didn't check off any tasks.`,
          '',
          '**Next iteration should:**',
          '1. Review the changes made and determine which tasks were addressed',
          '2. Update the PR body to check off completed task checkboxes',
          '3. If work was unrelated to tasks, continue with remaining tasks',
        );
      }
    }

    if (errorType || errorCategory) {
      summaryLines.push(
        '',
        '### 🔍 Failure Classification',
        `| Error type | ${errorType || 'unknown'} |`,
        `| Error category | ${errorCategory || 'unknown'} |`,
      );
      if (errorRecovery) {
        summaryLines.push(`| Suggested recovery | ${errorRecovery} |`);
      }
    }

    summaryLines.push(`llm-ticked-tasks: ${Math.max(0, Math.floor(toNumber(inputs.llm_ticked_tasks, 0)))}`);

    // LLM analysis details - show which provider was used for task completion detection
    if (llmAnalysisRun && llmProvider) {
      const providerIcon = llmProvider === 'regex-fallback' ? '🔶' : '✅';
      const providerLabel = llmProvider === 'github-models' ? 'GitHub Models' :
        llmProvider === 'openai' ? 'OpenAI' :
          llmProvider === 'anthropic' ? 'Anthropic' :
            llmProvider === 'regex-fallback' ? 'Regex (fallback)' : llmProvider;
      const confidencePercent = Math.round(llmConfidence * 100);

      summaryLines.push(
        '',
        '### 🧠 Task Analysis',
        `| Provider | ${providerIcon} ${providerLabel} |`,
      );

      // Show model name if available
      if (llmModel && llmModel !== 'unknown') {
        summaryLines.push(`| Model | ${llmModel} |`);
      }

      summaryLines.push(`| Confidence | ${confidencePercent}% |`);

      // Show quality metrics if available
      if (sessionDataQuality) {
        const qualityIcon = sessionDataQuality === 'high' ? '🟢' :
          sessionDataQuality === 'medium' ? '🟡' :
            sessionDataQuality === 'low' ? '🟠' : '🔴';
        summaryLines.push(`| Data Quality | ${qualityIcon} ${sessionDataQuality} |`);
      }
      if (sessionEffortScore > 0) {
        summaryLines.push(`| Effort Score | ${sessionEffortScore}/100 |`);
      }

      // Show BS detection warnings if confidence was adjusted
      if (llmConfidenceAdjusted && llmRawConfidence !== llmConfidence) {
        const rawPercent = Math.round(llmRawConfidence * 100);
        summaryLines.push(
          '',
          `> ⚠️ **Confidence adjusted**: Raw confidence was ${rawPercent}%, adjusted to ${confidencePercent}% based on session quality metrics.`
        );
      }

      // Show specific quality warnings if present
      if (llmQualityWarnings) {
        summaryLines.push(
          '',
          '#### Quality Warnings',
        );
        // Parse warnings (could be JSON array or comma-separated)
        let warnings = [];
        try {
          warnings = JSON.parse(llmQualityWarnings);
        } catch {
          warnings = llmQualityWarnings.split(';').filter(w => w.trim());
        }
        for (const warning of warnings) {
          summaryLines.push(`- ⚠️ ${warning.trim()}`);
        }
      }

      // Analysis data health check
      if (analysisTextLength > 0 && analysisTextLength < 200 && agentFilesChanged > 0) {
        summaryLines.push(
          '',
          `> 🔴 **Data Loss Alert**: Analysis text was only ${analysisTextLength} chars despite ${agentFilesChanged} file changes. Task detection may be inaccurate.`
        );
      }

      if (llmProvider === 'regex-fallback') {
        summaryLines.push(
          '',
          `> ⚠️ No LLM provider was available; used ${providerLabel} instead. Task detection quality may be reduced.`,
        );
      }
    } else if (agentChangesMade === 'true' && iteration > 0) {
      // Warn when LLM analysis didn't run but agent made changes
      // This indicates an infrastructure issue that should be investigated
      summaryLines.push(
        '',
        '### ⚠️ Task Analysis Unavailable',
        '> **Warning**: LLM-powered task completion analysis did not run for this iteration.',
        '> This may be due to:',
        '> - Missing analysis dependencies or scripts',
        '> - Failed PR body fetch',
        '> - Session data not captured',
        '>',
        '> Task checkboxes may not be automatically updated. Please review manually.',
      );
    }

    if (isTransientFailure) {
      summaryLines.push(
        '',
        '### ♻️ Transient Issue Detected',
        'This run failed due to a transient issue. The failure counter has been reset to avoid pausing the loop.',
      );
    }

    if (action === 'defer') {
      summaryLines.push(
        '',
        '### ⏳ Deferred',
      );
      if (baseReason === 'verification-capacity-held') {
        summaryLines.push(
          'Verification is deferred by router capacity holds. Keepalive will recheck capacity on the next evaluation.',
        );
      } else {
        summaryLines.push(
          'Keepalive deferred due to a transient Gate cancellation (likely rate limits). It will retry later.',
          '',
          recoveryText.deferImmediateRetry,
        );
      }
    }

    // Show failure tracking prominently if there are failures
    if (failure.count > 0) {
      summaryLines.push(
        '',
        '### ⚠️ Failure Tracking',
        `| Consecutive failures | ${failure.count}/${failureThreshold} |`,
        `| Reason | ${failure.reason || 'unknown'} |`,
      );
      if (normalise(failure.reason) === 'agent-run-failed') {
        if (failure.count >= failureThreshold || baseReason === 'failure-threshold') {
          summaryLines.push(
            `| Pause status | ⏸️ Paused at failure threshold (${failure.count}/${failureThreshold}) |`,
          );
        }
        summaryLines.push(`| Pause clears on | ${pauseClearEventsText} |`);
      }
    }

    // Rate limit exhaustion - special case with detailed token status
    const isRateLimitExhausted = summaryReason === 'rate-limit-exhausted' || 
      baseReason === 'rate-limit-exhausted' ||
      action === 'defer' && (summaryReason?.includes('rate') || baseReason?.includes('rate'));
    
    if (isRateLimitExhausted) {
      summaryLines.push(
        '',
        '### 🛑 Agent Stopped: API capacity depleted',
        '',
        '**All available API token pools have been exhausted.** The agent cannot make progress until rate limits reset.',
        '',
        '| Status | Details |',
        '|--------|---------|',
        `| Reason | ${summaryReason || baseReason || 'API rate limits exhausted'} |`,
        '| Capacity | All token pools at/near limit |',
        '| Recovery | Automatic when limits reset (usually ~1 hour) |',
        '',
        '**This is NOT a code or prompt problem** - it is a resource limit that will automatically resolve.',
        '',
        '_To resume immediately: Wait for rate limit reset, or add additional API tokens._',
      );
    }

    const focusTask = currentFocus || fallbackFocus;
    const shouldRecordAttempt = action === 'run' && reason !== 'verify-acceptance';
    let attemptedTasks = normaliseAttemptedTasks(previousState?.attempted_tasks);
    if (shouldRecordAttempt) {
      const attemptLabel = focusTask || (tasksCompletedThisRound > 0 ? 'checkbox-progress' : 'no-focus');
      if (attemptLabel) {
        attemptedTasks = updateAttemptedTasks(attemptedTasks, attemptLabel, metricsIteration);
      }
    }

    let verification = previousState?.verification && typeof previousState.verification === 'object'
      ? { ...previousState.verification }
      : {};
    if (tasksUnchecked > 0) {
      verification = {};
    } else if (reason === 'verify-acceptance') {
      const previousAttemptCount = toNumber(verification?.attempt_count, 0);
      verification = {
        status: runResult === 'success' ? 'done' : 'failed',
        iteration: nextIteration,
        attempt_count: previousAttemptCount + 1,
        last_result: runResult || '',
        updated_at: new Date().toISOString(),
      };
    } else if (reason === 'fix-verification-gaps') {
      const previousAttemptCount = toNumber(verification?.attempt_count, 0);
      if (runResult === 'success') {
        // A successful fix run doesn't prove acceptance criteria are met.
        // Clear verification state (except attempt_count) so that
        // needsVerification triggers a fresh verifier pass next iteration.
        verification = {
          attempt_count: previousAttemptCount + 1,
        };
      } else {
        // Fix failed — keep as failed so needsVerificationRetry can
        // decide whether to retry or exhaust.
        verification = {
          status: 'failed',
          iteration: nextIteration,
          attempt_count: previousAttemptCount + 1,
          last_result: runResult || '',
          updated_at: new Date().toISOString(),
        };
      }
    }

    const newState = {
      trace: stateTrace || previousState?.trace || '',
      pr_number: prNumber,
      ...(resolvedHeadSha ? { head_sha: resolvedHeadSha } : {}),
      iteration: nextIteration,
      max_iterations: maxIterations,
      last_action: action,
      last_reason: summaryReason,
      failure,
      error_type: errorType,
      error_category: errorCategory,
      tasks: { total: tasksTotal, unchecked: tasksUnchecked },
      gate_conclusion: gateConclusion,
      failure_threshold: failureThreshold,
      // Clear running status when summary is updated (agent completed or failed)
      running: false,
      // Track task reconciliation for next iteration
      needs_task_reconciliation: madeChangesButNoTasksChecked,
      // Preserve last/previous file-change counts when no agent actually ran so
      // that productivity history isn't destroyed by wait/review iterations.
      last_files_changed: actionRunsAgent
        ? agentFilesChanged
        : toNumber(previousState?.last_files_changed, 0),
      prev_files_changed: actionRunsAgent
        ? toNumber(previousState?.last_files_changed, 0)
        : toNumber(previousState?.prev_files_changed, 0),
      // Track consecutive rounds without task completion (agent prompt + stall signals)
      rounds_without_task_completion: roundsWithoutTaskCompletion,
      // Infrastructure failure detection (zero files + zero tasks multiple rounds)
      consecutive_zero_activity_rounds: consecutiveZeroActivityRounds,
      consecutive_dispatch_refusals: consecutiveDispatchRefusals,
      ...(lastDispatchRefusalAt ? { last_dispatch_refusal_at: lastDispatchRefusalAt } : {}),
      ...(dispatchRefusalHeadSha ? { dispatch_refusal_head_sha: dispatchRefusalHeadSha } : {}),
      ...(dispatchRefusalAgent ? { dispatch_refusal_agent: dispatchRefusalAgent } : {}),
      complete_gate_failure_rounds: completeGateFailureRounds,
      complete_gate_failure_rounds_max: completeGateFailureMax,
      // Track consecutive fix attempts so evaluate can bypass after threshold
      consecutive_fix_rounds: consecutiveFixRounds,
      // Cumulative task completion counter (never resets) for long-term productivity signal
      total_tasks_completed:
        toNumber(previousState?.total_tasks_completed, 0) +
        Math.max(0, tasksCompletedThisRound),
      // Quality metrics for analysis validation
      last_effort_score: sessionEffortScore,
      last_data_quality: sessionDataQuality,
      attempted_tasks: attemptedTasks,
      last_focus: focusTask || '',
      verification,
      deterministic_gates: previousState?.deterministic_gates,
      keepalive_enabled: keepaliveEnabled,
      autofix_enabled: autofixEnabled,
      timeout: {
        resolved_minutes: timeoutStatus.resolvedMinutes,
        default_minutes: timeoutStatus.defaultMinutes,
        extended_minutes: timeoutStatus.extendedMinutes,
        override_minutes: timeoutStatus.overrideMinutes,
        source: timeoutStatus.source,
        label: timeoutStatus.label,
        elapsed_minutes: timeoutStatus.elapsedMs ? Math.floor(timeoutStatus.elapsedMs / 60000) : null,
        remaining_minutes: timeoutStatus.remainingMs ? Math.ceil(timeoutStatus.remainingMs / 60000) : null,
        usage_ratio: timeoutStatus.usageRatio,
        warning: timeoutStatus.warning || null,
      },
    };

    const ordinaryProgressAfterRecovery =
      !isForceRetry &&
      actionRunsAgent &&
      runResult === 'success' &&
      (agentFilesChanged > 0 || tasksCompletedThisRound > 0 || checklistChanged);
    const forcedLeaseExecutedAgent =
      actionRunsAgent &&
      (agentExecutionStarted === null ? true : agentExecutionStarted) &&
      Boolean(runResult) &&
      !['skipped', 'cancelled'].includes(runResult);
    const recoveryLeaseBudgetChanged =
      Object.keys(previousRecoveryLease).length > 0 &&
      toNumber(previousRecoveryLease.max_iterations, maxIterations) !== maxIterations;
    if (
      isForceRetry &&
      previousRecoveryLease.status === 'issued' &&
      !isSuccessStop &&
      !isNeutralStop
    ) {
      const forcedLeaseStatus = forcedLeaseExecutedAgent ? 'consumed' : 'deferred';
      newState.recovery_lease = {
        ...previousRecoveryLease,
        status: forcedLeaseStatus,
        ...(forcedLeaseExecutedAgent
          ? { consumed_at: new Date().toISOString() }
          : {
              deferred_at: new Date().toISOString(),
              deferred_reason: summaryReason,
            }),
      };
    } else if (shouldIssueTerminalRecoveryLease || shouldRetryDeferredFailureLease) {
      const leaseKey = shouldIssueTerminalRecoveryLease
        ? recoveryLeaseKey
        : deferredFailureLeaseKey;
      const leaseReason = shouldIssueTerminalRecoveryLease
        ? recoveryLeaseReason
        : 'agent-run-failed';
      const retryingDeferredLease =
        shouldRetryDeferredFailureLease ||
        (recoveryLeaseMatches && previousRecoveryLease.status === 'deferred');
      const dispatchedAt = new Date().toISOString();
      newState.recovery_lease = {
        key: leaseKey,
        reason: leaseReason,
        status: 'issued',
        issued_at: retryingDeferredLease
          ? previousRecoveryLease.issued_at || dispatchedAt
          : dispatchedAt,
        last_dispatched_at: dispatchedAt,
        dispatch_attempt: retryingDeferredLease
          ? toNumber(previousRecoveryLease.dispatch_attempt, 1) + 1
          : 1,
        iteration: nextIteration,
        max_iterations: maxIterations,
      };
    } else if (
      Object.keys(previousRecoveryLease).length > 0 &&
      !recoveryLeaseBudgetChanged &&
      !ordinaryProgressAfterRecovery &&
      !isSuccessStop &&
      !isNeutralStop
    ) {
      newState.recovery_lease = previousRecoveryLease;
    }

    // Persist agent delegation state when in auto mode
    if (agentRoutingMode === 'auto' || previousState?.current_agent) {
      const { countRoundsSinceSwitch } = require('./agent_delegation_policy.js');
      const previousDelegationLog = Array.isArray(previousState?.delegation_log)
        ? previousState.delegation_log
        : [];
      const previousSwitchCount = toNumber(previousState?.switch_count, 0);
      const previousLastSwitchIteration = toNumber(previousState?.last_switch_iteration, 0);
      const previousEffectivenessHistory = Array.isArray(previousState?.effectiveness_history)
        ? previousState.effectiveness_history
        : [];
      const previousAttemptsSinceSwitch = countRoundsSinceSwitch(
        previousState || {},
        previousState?.current_agent || agentType,
      );

      // Build effectiveness entry for this round. Record `run`, `fix`, and
      // `conflict` rounds: a stuck agent burns fix/conflict rounds without
      // commits too, and excluding them hid those stalled rounds from
      // effectiveness_history so the stall detector under-counted (#2268).
      // Omit rounds where the agent never ran so infrastructure interruptions
      // do not count toward a stall and trigger an agent switch.
      const recordEffectiveness =
        actionRunsAgent &&
        agentExecutionStarted !== false &&
        runResult !== 'skipped' &&
        runResult !== 'cancelled' &&
        !(runResult && runResult !== 'success' && transientDetails.category === ERROR_CATEGORIES.transient);
      const effectivenessEntry = recordEffectiveness ? {
        iteration: nextIteration,
        agent: agentType,
        commits: agentCommitSha ? 1 : 0,
        tasks: Math.max(0, tasksCompletedThisRound),
        gate: gateConclusion === 'success' ? 'pass' : 'fail',
        files_changed: agentFilesChanged,
        ...(runResult ? { run_result: runResult } : {}),
      } : null;

      const effectivenessHistory = effectivenessEntry
        ? [...previousEffectivenessHistory, effectivenessEntry].slice(-10)
        : previousEffectivenessHistory;

      newState.current_agent = agentType;
      newState.delegation_reason = delegationReason || previousState?.delegation_reason || '';
      newState.delegation_source = delegationSource || previousState?.delegation_source || '';
      // Do not retain a prior exploration policy_version when this decision has none.
      newState.policy_version = policyVersion || '';
      newState.effectiveness_history = effectivenessHistory;

      const previousAgentKey = normalise(previousState?.current_agent || '').toLowerCase();
      const nextAgentKey = normalise(agentType || '').toLowerCase();
      const explicitAgentChange = Boolean(
        !delegationShouldSwitch &&
        previousAgentKey &&
        nextAgentKey &&
        previousAgentKey !== nextAgentKey,
      );

      if (delegationShouldSwitch) {
        newState.switch_count = previousSwitchCount + 1;
        newState.last_switch_iteration = nextIteration;
        newState.attempts_since_switch = recordEffectiveness ? 1 : 0;
        newState.delegation_log = [
          ...previousDelegationLog,
          {
            iteration: nextIteration,
            previous_agent: previousState?.current_agent || '',
            chosen_agent: agentType,
            reason: delegationReason,
            timestamp: new Date().toISOString(),
          },
        ].slice(-10);
      } else if (explicitAgentChange) {
        newState.switch_count = previousSwitchCount;
        newState.last_switch_iteration = nextIteration;
        newState.attempts_since_switch = recordEffectiveness ? 1 : 0;
        newState.delegation_log = previousDelegationLog;
      } else {
        newState.switch_count = previousSwitchCount;
        newState.last_switch_iteration = previousLastSwitchIteration;
        newState.attempts_since_switch = previousAttemptsSinceSwitch + (recordEffectiveness ? 1 : 0);
        newState.delegation_log = previousDelegationLog;
      }
    }

    const attemptEntry = buildAttemptEntry({
      iteration: metricsIteration,
      action,
      reason: summaryReason,
      runResult,
      promptMode,
      promptFile,
      gateConclusion,
      errorCategory,
      errorType,
      tasksTotal,
      tasksUnchecked,
      tasksCompletedDelta: tasksCompletedThisRound,
      allComplete: allTasksComplete,
    });
    newState.attempts = updateAttemptHistory(previousState?.attempts, attemptEntry);

    const summaryOutcome = runResult || summaryReason || action || 'unknown';
    if (action === 'run' || runResult) {
      await writeStepSummary({
        core,
        iteration: nextIteration,
        maxIterations,
        tasksTotal,
        tasksUnchecked,
        tasksCompletedDelta: tasksCompletedThisRound,
        agentFilesChanged,
        outcome: summaryOutcome,
      });
    }

    if (Object.keys(previousAttention).length > 0) {
      newState.attention = { ...previousAttention };
    }

    if (core && typeof core.setOutput === 'function') {
      core.setOutput('error_type', errorType || '');
      core.setOutput('error_category', errorCategory || '');
    }

    const shouldEscalate = escalationRequired || stop;
    const shouldClearStaleHumanBlockers =
      isSuccessStop ||
      (previousAuthorityChallenge && runResult === 'success') ||
      (gateConclusion === 'success' &&
        tasksUnchecked === 0 &&
        runResult === 'success' &&
        (action === 'run' || action === 'fix'));

    const attentionKey = [
      summaryReason,
      runResult,
      errorCategory,
      errorType,
      agentExitCode,
      authorityEvidence.fingerprint,
    ].filter(Boolean).join('|');
    const priorAttentionKey = normalise(previousAttention.key);
    const previousAttentionHasLegacyOwnership =
      Object.keys(previousAttention).length > 0 &&
      !normalise(previousAttention.owner) &&
      !normalise(previousAttention.disposition);
    const previousAttentionAutomationOwned =
      (previousAttention.owner === 'automation' &&
        ['automation-retry', 'challenge-due'].includes(previousAttention.disposition)) ||
      previousAttentionHasLegacyOwnership;
    let challengeState = null;
    const mayConsumeAuthorityLedger =
      agentExecutionStarted === null || agentExecutionStarted === true;
    if (shouldEscalate && escalationDisposition === 'challenge-due' && authorityEvidence.fingerprint) {
      if (mayConsumeAuthorityLedger) {
      try {
        const repository = `${context.repo.owner}/${context.repo.repo}`;
        const request = requester(github);
        const repoInfo = await request('GET', `/repos/${repository}`);
        const dueAt = new Date().toISOString();
        const expiresAt = new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString();
        challengeState = await beginChallenge({
          request, repository, prNumber,
          defaultBranch: repoInfo.default_branch,
          fingerprint: authorityEvidence.fingerprint,
          headSha: inputs.head_sha ?? inputs.headSha,
          dueAt, expiresAt,
          expectedGeneration: previousAuthorityChallenge ? previousAttention.generation || null : null,
        });
        if (challengeState.status !== 'available' || Date.parse(challengeState.expires_at) <= Date.now()) {
          escalationDisposition = 'automation-retry';
          challengeState = null;
        }
      } catch (error) {
        core?.warning?.(`Authority generation unavailable: ${error.message}`);
        escalationDisposition = 'automation-retry';
      }
      } else if (
        previousAttention.disposition === 'challenge-due' &&
        previousAttention.generation &&
        previousAttention.boundary_fingerprint
      ) {
        try {
          const repository = `${context.repo.owner}/${context.repo.repo}`;
          const request = requester(github);
          const claim = previousAttention.nonce && previousAttention.sweep_run_id &&
            previousAttention.sweep_run_attempt
            ? {
                generation: previousAttention.generation,
                boundary_fingerprint: previousAttention.boundary_fingerprint,
                due_at: previousAttention.challenge_due_at,
                expires_at: previousAttention.expires_at,
                head_sha: inputs.head_sha ?? inputs.headSha,
                nonce: previousAttention.nonce,
                sweep_run_id: previousAttention.sweep_run_id,
                sweep_run_attempt: previousAttention.sweep_run_attempt,
              }
            : null;
          const recovery = await reopenUnconfirmedChallenge({
            request,
            repository,
            prNumber,
            claim,
            ownerAttempt: authorityOwnerAttempt ||
              `${repository.toLowerCase()}:${context.runId || process.env.GITHUB_RUN_ID || ''}:` +
              `${context.runAttempt || process.env.GITHUB_RUN_ATTEMPT || ''}`,
            provider: agentType,
            headSha: inputs.head_sha ?? inputs.headSha,
            // Presentation outputs cannot prove that an exact worker attempt did not start.
            // Only the attempt-bound workflow reporter may reopen a consumed receipt.
            workerEvidence: 'unknown',
          });
          if (recovery.status === 'reopened' && recovery.state) {
            challengeState = {
              status: 'available',
              generation: recovery.state.generation,
              due_at: recovery.state.due_at,
              expires_at: recovery.state.expires_at,
            };
          } else {
            escalationDisposition = 'automation-retry';
          }
        } catch (error) {
          core?.warning?.(`Authority reopen after skipped execution unavailable: ${error.message}`);
          escalationDisposition = 'automation-retry';
        }
      } else {
        escalationDisposition = 'automation-retry';
      }
    }
    if (escalationDisposition === 'challenge-due' && !challengeState) {
      escalationDisposition = 'automation-retry';
    }
    const challengeDueAt = challengeState?.due_at || null;
    let effectiveDisposition = escalationDisposition;
    if (shouldEscalate) {
      const firstSeenAt = priorAttentionKey === attentionKey
        ? previousAttention.first_seen_at || new Date().toISOString()
        : new Date().toISOString();
      if (escalationDisposition === 'needs-human') {
        newState.attention = {
          key: attentionKey,
          disposition: 'needs-human',
          owner: 'human',
          first_seen_at: previousAttention.first_seen_at || firstSeenAt,
          challenge_started_at: previousAttention.challenge_due_at || firstSeenAt,
          confirmed_at: new Date().toISOString(),
          confirmation: 'scheduled-current-state-recheck-reproduced-auth-boundary',
          boundary_fingerprint: authorityEvidence.fingerprint,
          boundary_detail: authorityEvidence.detail,
          human_action: authorityEvidence.humanAction,
          next_action: authorityEvidence.humanAction,
        };
      } else {
        const recoveryOwnerAttempt = String(authorityOwnerAttempt ||
          `${context.repo.owner}/${context.repo.repo}:` +
          `${context.runId || process.env.GITHUB_RUN_ID || ''}:` +
          `${context.runAttempt || process.env.GITHUB_RUN_ATTEMPT || ''}`).toLowerCase();
        const attemptBoundRecoveryCandidate = escalationDisposition === 'automation-retry' &&
          agentExecutionStarted === false &&
          previousAttention.disposition === 'challenge-due' &&
          previousAttention.generation &&
          /^[a-z0-9_.-]+\/[a-z0-9_.-]+:\d+:\d+$/.test(recoveryOwnerAttempt);
        let attemptBoundRecoveryMarkers = {};
        if (attemptBoundRecoveryCandidate) {
          try {
            const repository = `${context.repo.owner}/${context.repo.repo}`.toLowerCase();
            const request = requester(github);
            const ownsRecoveryReceipt = await authorityAttemptOwnsRecoveryReceipt({
              request,
              repository,
              prNumber,
              ownerAttempt: recoveryOwnerAttempt,
            });
            if (ownsRecoveryReceipt) {
              attemptBoundRecoveryMarkers = {
                recovery_generation: previousAttention.generation,
                recovery_owner_attempt: recoveryOwnerAttempt,
              };
            }
          } catch (error) {
            core?.warning?.(
              `Authority recovery marker ownership check failed: ${error.message}`,
            );
          }
        }
        // A later retry may write this summary before the original attempt's
        // reporter projects its settled receipt. Keep that attempt's markers.
        const pendingRecovery = escalationDisposition === 'automation-retry' &&
          previousAttention.owner === 'automation' &&
          previousAttention.disposition === 'automation-retry' &&
          /^[a-f0-9]{64}$/.test(previousAttention.recovery_generation || '') &&
          /^[a-z0-9_.-]+\/[a-z0-9_.-]+:\d+:\d+$/.test(
            previousAttention.recovery_owner_attempt || '');
        const preservePendingChallenge = attemptBoundRecoveryCandidate &&
          previousAttention.disposition === 'challenge-due' &&
          /^[a-f0-9]{64}$/.test(previousAttention.generation || '');
        effectiveDisposition = preservePendingChallenge
          ? 'challenge-due'
          : escalationDisposition;
        newState.attention = {
          key: attentionKey,
          disposition: effectiveDisposition,
          owner: 'automation',
          first_seen_at: firstSeenAt,
          challenge_due_at: preservePendingChallenge
            ? previousAttention.challenge_due_at
            : challengeDueAt,
          generation: preservePendingChallenge
            ? previousAttention.generation
            : (challengeState?.generation || ''),
          expires_at: preservePendingChallenge
            ? previousAttention.expires_at
            : (challengeState?.expires_at || ''),
          boundary_fingerprint: effectiveDisposition === 'challenge-due'
            ? (preservePendingChallenge
              ? previousAttention.boundary_fingerprint
              : authorityEvidence.fingerprint)
            : '',
          boundary_detail: effectiveDisposition === 'challenge-due'
            ? (preservePendingChallenge
              ? previousAttention.boundary_detail
              : authorityEvidence.detail)
            : '',
          ...(Object.keys(attemptBoundRecoveryMarkers).length ? attemptBoundRecoveryMarkers : pendingRecovery ? {
            recovery_generation: previousAttention.recovery_generation,
            recovery_owner_attempt: previousAttention.recovery_owner_attempt,
          } : {}),
          next_action: effectiveDisposition === 'challenge-due'
            ? 'Independently rerun the current operation and confirm the same redacted authority-boundary fingerprint.'
            : 'Route to automation retry/backoff, CI repair, alternate agent, or review fallback.',
        };
        if (preservePendingChallenge && shouldIssueTerminalRecoveryLease) {
          if (Object.keys(previousRecoveryLease).length) {
            newState.recovery_lease = previousRecoveryLease;
          } else {
            delete newState.recovery_lease;
          }
        }
      }
    }

    // NOTE: Failure comment posting removed - handled by reusable-*-run.yml with proper deduplication
    // This prevents duplicate failure notifications on PRs

    try {
      let summaryCommentId = migrateSummaryWriter ? 0 : commentId;
      const persistSummary = async (body) => {
        if (summaryCommentId) {
          await github.rest.issues.updateComment({
            owner: context.repo.owner,
            repo: context.repo.repo,
            comment_id: summaryCommentId,
            body,
          });
        } else {
          const created = await github.rest.issues.createComment({
            owner: context.repo.owner,
            repo: context.repo.repo,
            issue_number: prNumber,
            body,
          });
          summaryCommentId = Number(created?.data?.id) || 0;
        }
      };

      if (shouldClearStaleHumanBlockers) {
        const cleanup = await clearStaleHumanBlockerLabels({
          github,
          owner: context.repo.owner,
          repo: context.repo.repo,
          prNumber,
          core,
          automationOwned: previousAttentionAutomationOwned,
        });
        if (previousAttentionAutomationOwned && cleanup.complete) {
          delete newState.attention;
        } else if (previousAuthorityChallenge && runResult === 'success') {
          if (cleanup.complete) {
            delete newState.attention;
          } else {
            newState.attention = {
              ...previousAttention,
              cleanup_pending_label: true,
              next_action: 'Retry removal of the automation-owned agent:needs-attention label after recovery.',
            };
          }
        }
      }

      if (escalationDisposition === 'needs-human') {
        // First persist a durable automation-owned transition containing the
        // exact action. If either later API call fails, the PR never falls back
        // to an actionless or falsely human-owned state.
        const pendingAttention = {
          key: attentionKey,
          disposition: 'challenge-due',
          owner: 'automation',
          first_seen_at: previousAttention.first_seen_at || new Date().toISOString(),
          challenge_due_at: pendingAuthorityClaim.due_at,
          generation: pendingAuthorityClaim.generation,
          expires_at: pendingAuthorityClaim.expires_at,
          boundary_fingerprint: authorityEvidence.fingerprint,
          boundary_detail: authorityEvidence.detail,
          confirmation_pending_label: true,
          next_action: authorityEvidence.humanAction,
        };
        const pendingState = {
          ...newState,
          attention: pendingAttention,
        };
        const pendingLines = [
          ...summaryLines,
          '',
          '### ⏳ Confirmed Authority Boundary – Applying Blocker',
          '',
          `**Exact human action:** ${authorityEvidence.humanAction}`,
          '',
          formatStateComment(pendingState),
        ];
        await persistSummary(pendingLines.join('\n'));

        try {
          await github.rest.issues.addLabels({
            owner: context.repo.owner,
            repo: context.repo.repo,
            issue_number: prNumber,
            labels: ['needs-human'],
          });
          hardHumanLabelApplied = true;
        } catch (error) {
          escalationDisposition = 'challenge-due';
          effectiveDisposition = escalationDisposition;
          newState.attention = pendingState.attention;
          core?.warning?.(`Failed to apply needs-human; retaining durable authority challenge: ${error.message}`);
        }

        if (hardHumanLabelApplied) {
          if (pendingAuthorityClaim) {
            const repository = `${context.repo.owner}/${context.repo.repo}`;
            const confirmation = {
              request: requester(github), repository, prNumber, claim: pendingAuthorityClaim,
              ownerAttempt: `${repository.toLowerCase()}:${context.runId || process.env.GITHUB_RUN_ID || ''}:${context.runAttempt || process.env.GITHUB_RUN_ATTEMPT || ''}`,
              provider: agentType,
              headSha: inputs.head_sha ?? inputs.headSha,
            };
            // Confirmation cannot grant another run: it only settles the same
            // consumed receipt after needs-human was applied. Retry once for
            // an ambiguous PR read or conditional ledger write before leaving
            // the hard label and receipt pending for operator reconciliation.
            for (let attempt = 0; attempt < 2 && !authorityChallengeConfirmed; attempt++) {
              try {
                authorityChallengeConfirmed = await confirmChallenge(confirmation);
              } catch (error) {
                core?.warning?.(`Authority receipt confirmation unavailable: ${error.message}`);
              }
            }
            if (!authorityChallengeConfirmed) {
              const repository = `${context.repo.owner}/${context.repo.repo}`;
              let recovery = { status: 'uncertain' };
              try {
                recovery = await reopenUnconfirmedChallenge({
                  request: requester(github), repository, prNumber, claim: pendingAuthorityClaim,
                  ownerAttempt: `${repository.toLowerCase()}:${context.runId || process.env.GITHUB_RUN_ID || ''}:${context.runAttempt || process.env.GITHUB_RUN_ATTEMPT || ''}`,
                  provider: agentType,
                  headSha: inputs.head_sha ?? inputs.headSha,
                  workerEvidence: 'unknown',
                });
              } catch (error) {
                core?.warning?.(`Authority confirmation reconciliation unavailable: ${error.message}`);
              }
              if (recovery.status === 'confirmed') {
                authorityChallengeConfirmed = true;
              } else {
                escalationDisposition = 'challenge-due';
                effectiveDisposition = escalationDisposition;
                newState.attention = {
                  ...pendingAttention,
                  generation: recovery.state?.generation || pendingAttention.generation,
                  challenge_due_at: recovery.state?.due_at || pendingAttention.challenge_due_at,
                  expires_at: recovery.state?.expires_at || pendingAttention.expires_at,
                  confirmation_pending_label: true,
                  next_action: 'Reconcile the unconfirmed authority challenge and workflow-owned needs-human label.',
                };
                if (recovery.status === 'reopened') {
                  // Reopening is allowed only after a fresh same-head read proves
                  // that needs-human is already absent. Never infer label ownership
                  // from addLabels success or delete a concurrent human blocker.
                  newState.attention.confirmation_pending_label = false;
                }
              }
            }
          }
          if (authorityChallengeConfirmed) summaryLines.push(
            '',
            '### 🛑 Independent Authority Challenge Confirmed',
            '',
            'A scheduled current-state recheck reproduced the same external authority boundary.',
            `**Exact human action:** ${authorityEvidence.humanAction}`,
          );
        }
      }

      // Render terminal guidance only after receipt ownership and authority
      // reconciliation have selected the final disposition. Rendering from the
      // earlier escalation candidate can falsely advertise an ordinary retry
      // while a consumed authority receipt is being preserved as challenge-due.
      if (!isRateLimitExhausted && stop) {
        const challengeDue = effectiveDisposition === 'challenge-due';
        summaryLines.push(
          '',
          challengeDue
            ? '### 🔎 Paused – Independent Authority Challenge Required'
            : '### 🔁 Paused – Automation Recovery Required',
          '',
          challengeDue
            ? 'The keepalive loop found a possible access boundary. Automation must verify it before asking a human.'
            : 'The keepalive loop paused this execution strategy after repeated failures; ownership remains with automation.',
          '',
          '**To resume:**',
          challengeDue
            ? '1. Reproduce the access failure from current state and verify the exact unavailable permission or secret'
            : '1. Route the failure to CI repair, retry/backoff, alternate-agent, review fallback, or issue decomposition',
          '2. Record a concrete next action and responsible automation worker',
          '3. Use `needs-human` only after an independent review proves a real authority boundary',
          '4. Re-run Gate or apply the automation retry path',
          '',
          '_Or manually edit this comment to reset `failure: {}` in the state below._',
        );
      }

      summaryLines.push('', formatStateComment(newState));
      const body = summaryLines.join('\n');
      await persistSummary(body);

      if (isForceRetry && forcedLeaseExecutedAgent) {
        try {
          await github.rest.issues.removeLabel({
            owner: context.repo.owner,
            repo: context.repo.repo,
            issue_number: prNumber,
            name: 'agent:retry',
          });
        } catch (error) {
          if (
            error?.status !== 404 &&
            !String(error?.message || '').includes('Label does not exist')
          ) {
            core?.warning?.(`Failed to consume agent:retry label: ${error.message}`);
          }
        }
      }

      // Append to the work log comment (best-effort; failures don't block the loop)
      try {
        const logEntry = formatWorkLogEntry({
          iteration: nextIteration,
          action,
          reason: summaryReason,
          runResult,
          agentType,
          agentFilesChanged,
          tasksCompletedDelta: Math.max(0, tasksCompletedThisRound),
          tasksTotal,
          tasksUnchecked,
          agentCommitSha,
          gateConclusion,
          forceRetry: isForceRetry,
        });
        await appendWorkLogEntry({
          github,
          owner: context.repo.owner,
          repo: context.repo.repo,
          prNumber,
          entry: logEntry,
          core,
        });
      } catch (workLogError) {
        core?.warning?.(`[work-log] append failed: ${workLogError.message}`);
      }

      if (shouldEscalate) {
        const routingLabel = effectiveDisposition === 'needs-human'
          ? 'needs-human'
          : effectiveDisposition === 'challenge-due'
            ? 'agent:needs-attention'
            : 'agent:retry';
        const addRoutingLabel = () => github.rest.issues.addLabels({
          owner: context.repo.owner,
          repo: context.repo.repo,
          issue_number: prNumber,
          labels: [routingLabel],
        });
        try {
          const clearAutomationAttention = () => clearStaleHumanBlockerLabels({
            github,
            owner: context.repo.owner,
            repo: context.repo.repo,
            prNumber,
            core,
            automationOwned: previousAttentionAutomationOwned,
          });
          if (effectiveDisposition === 'needs-human') {
            // The hard blocker was applied before the human-owned state was
            // persisted. Only now may the recoverable label be removed.
            await clearAutomationAttention();
          } else if (effectiveDisposition === 'challenge-due') {
            // Adding an already-present label is idempotent. Never remove the
            // only sweep-routing signal while renewing or replacing a challenge.
            await addRoutingLabel();
          } else {
            // The direct workflow dispatch below owns the retry lease. Do not
            // add agent:retry: its labeled event could race a successful
            // dispatch, while GITHUB_TOKEN cannot wake a failed one. A failure
            // defers the durable lease for a later direct retry instead.
            await clearAutomationAttention();
          }
        } catch (error) {
          if (core) core.warning(`Failed to add ${effectiveDisposition} routing label: ${error.message}`);
        }
        // Every automation-owned terminal gets one immediate recovery lease.
        // Persist the issued/consumed lease across events so later ordinary
        // sweeps cannot mint another lease for the same terminal boundary.
      }
      const shouldDispatchBoundedAutomationRetry =
        (
          shouldEscalate &&
          effectiveDisposition === 'automation-retry' &&
          !isForceRetry &&
          (!stop || shouldIssueTerminalRecoveryLease)
        ) || shouldRetryDeferredFailureLease;
      if (shouldDispatchBoundedAutomationRetry) {
        try {
          await github.rest.actions.createWorkflowDispatch({
            owner: context.repo.owner,
            repo: context.repo.repo,
            workflow_id: retryWorkflowId,
            ref:
              context.payload?.repository?.default_branch ||
              context.payload?.pull_request?.base?.ref ||
              'main',
            inputs: {
              pr_number: String(prNumber),
              force_retry: 'true',
            },
          });
        } catch (error) {
          core?.warning?.(`Failed to dispatch bounded automation retry: ${error.message}`);
          if (newState.recovery_lease?.status === 'issued') {
            newState.recovery_lease = {
              ...newState.recovery_lease,
              status: 'deferred',
              deferred_at: new Date().toISOString(),
              deferred_reason: 'workflow-dispatch-failed',
            };
            try {
              await persistSummary(
                upsertStateCommentBody(body, formatStateComment(newState)),
              );
            } catch (stateError) {
              core?.warning?.(
                `Failed to persist deferred recovery lease: ${stateError.message}`,
              );
            }
          }
        }
      }

      // #2270 (FO-4/FO-5): when the loop terminal is tasks-complete, apply the
      // `automerge` label so the completed PR reaches the consumer in-repo guarded
      // merger in agents-81-gate-followups (the root belt conveyor and orchestrator
      // automerge sweep that also read it are retired). It is the only producer of
      // `automerge`. Idempotent: skip the add when the label is already present.
      // Skipped where no merger reads the label (apply_automerge_label=false: the
      // Workflows repo, whose agent PRs the local closer merges).
      if (isSuccessStop && !applyAutomergeLabel) {
        if (core) core.info(`automerge label not applied on PR #${prNumber}: no reader in this repository.`);
      } else if (isSuccessStop) {
        try {
          let alreadyLabelled = false;
          try {
            const { data: existing } = await github.rest.issues.listLabelsOnIssue({
              owner: context.repo.owner,
              repo: context.repo.repo,
              issue_number: prNumber,
              per_page: 100,
            });
            alreadyLabelled = (existing || []).some(
              (label) => normalise(label?.name).toLowerCase() === 'automerge',
            );
          } catch (error) {
            // If we cannot read labels, fall through and attempt the add — the
            // GitHub API is idempotent for an already-present label anyway.
            if (core) core.warning(`Unable to inspect labels before automerge add: ${error.message}`);
          }
          if (!alreadyLabelled) {
            await github.rest.issues.addLabels({
              owner: context.repo.owner,
              repo: context.repo.repo,
              issue_number: prNumber,
              labels: ['automerge'],
            });
            if (core) core.info(`Applied automerge label on tasks-complete for PR #${prNumber}.`);
          } else if (core) {
            core.info(`automerge label already present on PR #${prNumber}; skipping.`);
          }
        } catch (error) {
          if (core) core.warning(`Failed to add automerge label: ${error.message}`);
        }
      }
    } catch (error) {
      const rateLimitMessage = [error?.message, error?.response?.data?.message]
        .filter(Boolean)
        .join(' ');
      const rateLimitRemaining = toNumber(error?.response?.headers?.['x-ratelimit-remaining'], NaN);
      const rateLimitReset = error?.response?.headers?.['x-ratelimit-reset'];
      const rateLimitHit = hasRateLimitSignal(rateLimitMessage)
        || (error?.status === 403 && rateLimitRemaining === 0);
      if (rateLimitHit) {
        // Rate limit hit - this is a critical failure that needs human attention
        // We need to:
        // 1. Mark the step as failed so it's visible in the workflow
        // 2. Set outputs so a downstream step can notify the PR (with a different token)
        // 3. Write to step summary (doesn't use API)

        const resetTime = rateLimitReset
          ? new Date(Number(rateLimitReset) * 1000).toISOString()
          : 'unknown';
        const errorSummary = `GitHub API rate limit exceeded. Reset at: ${resetTime}. Remaining: ${rateLimitRemaining}`;

        if (core) {
          // Set outputs so workflow can use a different token pool to notify PR
          core.setOutput('rate_limit_hit', 'true');
          core.setOutput('rate_limit_error', errorSummary);
          core.setOutput('rate_limit_reset', resetTime);
          core.setOutput('rate_limit_remaining', String(rateLimitRemaining));
          core.setOutput('pr_number', String(prNumber));
          core.setOutput('action', action || '');
          core.setOutput('reason', summaryReason || reason || '');

          // Write to step summary (no API call needed)
          core.summary
            .addHeading('⚠️ Rate Limit Failure - Human Attention Required', 2)
            .addRaw(`**PR #${prNumber}** could not be updated due to GitHub API rate limits.\n\n`)
            .addRaw('The keepalive loop status may show as "running" but **no work is being done**.\n\n')
            .addTable([
              [{ data: 'Field', header: true }, { data: 'Value', header: true }],
              ['Error', rateLimitMessage || 'API rate limit exceeded'],
              ['Action', action || 'unknown'],
              ['Reason', summaryReason || reason || 'unknown'],
              ['Rate Limit Remaining', String(rateLimitRemaining)],
              ['Rate Limit Reset', resetTime],
              ['PR Number', String(prNumber)],
            ])
            .addRaw('\n\n**Action Required:**\n')
            .addList([
              'A downstream step will attempt to notify the PR using a different token',
              'If no notification appears, check the PR manually',
              'Wait for rate limit reset before retrying',
            ])
            .write();

          // Mark as failed so it's visible in the workflow UI
          core.setFailed(`Rate limit hit while updating PR #${prNumber}: ${errorSummary}`);
        }
        return;
      }
      throw error;
    }
  } finally {
    cache?.emitMetrics?.();
  }
}

/**
 * Mark that an agent is currently running by updating the summary comment.
 * This provides real-time visibility into the keepalive loop's activity.
 */
async function markAgentRunning({ github: rawGithub, context, core, inputs }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, task: KEEPALIVE_TASK });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const prNumber = Number(inputs.prNumber || inputs.pr_number || 0);
  if (!Number.isFinite(prNumber) || prNumber <= 0) {
    if (core) core.info('No PR number available for running status update.');
    return;
  }

  const agentType = normalise(inputs.agent_type ?? inputs.agentType) || _defaultAgent;
  const iteration = toNumber(inputs.iteration, 0);
  const maxIterations = toNumber(inputs.maxIterations ?? inputs.max_iterations, 0);
  const tasksTotal = toNumber(inputs.tasksTotal ?? inputs.tasks_total, 0);
  const tasksUnchecked = toNumber(inputs.tasksUnchecked ?? inputs.tasks_unchecked, 0);
  const stateTrace = normalise(inputs.trace || inputs.keepalive_trace || '');
  const runUrl = normalise(inputs.run_url ?? inputs.runUrl);

  const {
    state: previousState,
    commentId,
    commentAuthorLogin,
    commentAuthorType,
  } = await loadKeepaliveState({
    github,
    context,
    prNumber,
    trace: stateTrace,
  });
  const trustedSummaryAuthor = normalise(
    inputs.trusted_summary_author ?? inputs.trustedSummaryAuthor,
  ).toLowerCase();
  const existingSummaryAuthor = normalise(commentAuthorLogin).toLowerCase();
  const existingSummaryAuthorType = normalise(commentAuthorType).toLowerCase();
  const trustedSummaryAuthorType = expectedTrustedSummaryAuthorType(trustedSummaryAuthor);
  const migrateSummaryWriter = Boolean(
    commentId &&
    trustedSummaryAuthor &&
    (
      existingSummaryAuthor !== trustedSummaryAuthor ||
      existingSummaryAuthorType !== trustedSummaryAuthorType
    ),
  );
  if (migrateSummaryWriter) {
    core?.info?.(
      `Creating a trusted running summary; existing writer ` +
      `${existingSummaryAuthor || 'unknown'} is not ${trustedSummaryAuthor}; migrating known state.`,
    );
  }
  const prBody = await fetchPrBody({ github, context, prNumber, core });
  const focusSections = prBody ? parseKeepaliveChecklistSections(prBody) : {};
  const focusItems = extractChecklistItems(focusSections.tasks || focusSections.acceptance || '');
  const focusUnchecked = focusItems.filter((item) => !item.checked);
  const attemptedTasks = normaliseAttemptedTasks(previousState?.attempted_tasks);
  const attemptedKeys = new Set(attemptedTasks.map((entry) => entry.key));
  const suggestedFocus = focusUnchecked.find((item) => !attemptedKeys.has(normaliseTaskKey(item.text))) || focusUnchecked[0];

  // Capitalize agent name for display
  const agentDisplayName = agentType.charAt(0).toUpperCase() + agentType.slice(1);

  // Show iteration we're starting (current + 1)
  const displayIteration = iteration + 1;

  const runLinkText = runUrl ? ` ([view logs](${runUrl}))` : '';

  // Determine if in extended mode for display
  const inExtendedMode = displayIteration > maxIterations && maxIterations > 0;
  const iterationText = inExtendedMode
    ? `${maxIterations}+${displayIteration - maxIterations} (extended)`
    : `${displayIteration} of ${maxIterations || '∞'}`;

  const tasksCompleted = Math.max(0, tasksTotal - tasksUnchecked);
  const progressPct = tasksTotal > 0 ? Math.round((tasksCompleted / tasksTotal) * 100) : 0;

  const summaryLines = [
    '<!-- keepalive-loop-summary -->',
    `## 🤖 Keepalive Loop Status`,
    '',
    `**PR #${prNumber}** | Agent: **${agentDisplayName}** | Iteration **${iterationText}**`,
    '',
    '### 🔄 Agent Running',
    '',
    `**${agentDisplayName} is actively working on this PR**${runLinkText}`,
    '',
    `| Status | Value |`,
    `|--------|-------|`,
    `| Agent | ${agentDisplayName} |`,
    `| Iteration | ${iterationText} |`,
    `| Task progress | ${tasksCompleted}/${tasksTotal} (${progressPct}%) |`,
    `| Started | ${new Date().toISOString().replace('T', ' ').slice(0, 19)} UTC |`,
    '',
    '_This comment will be updated when the agent completes._',
  ];

  // Preserve state from previous summary (don't modify state while running)
  const preservedState = previousState || {};
  if (inputs.deterministic_gates) {
    const { data: pr } = await github.rest.pulls.get({ ...context.repo, pull_number: prNumber });
    const gates = await acceptanceGatePlan({
      github, context, pr, state: { deterministic_gates: inputs.deterministic_gates },
    });
    if (pr.head.sha !== inputs.deterministic_gates.head_sha ||
        gates.source_hash !== inputs.deterministic_gates.source_hash) {
      core?.warning('PR head or source acceptance criteria changed; skipping stale deterministic gate persistence');
    } else {
      preservedState.deterministic_gates = {
        head_sha: gates.head_sha, source_hash: gates.source_hash, results: gates.results,
      };
      await github.rest.pulls.update({
        ...context.repo, pull_number: prNumber, body: renderDeterministicGates(pr.body || '', gates),
      });
      summaryLines.push('', `Deterministic gates: ${gates.passed}/${gates.total} passed`);
    }
  }
  preservedState.running = true;
  preservedState.running_since = new Date().toISOString();
  const runningRunId = context.runId || process.env.GITHUB_RUN_ID || '';
  if (runningRunId) {
    preservedState.running_owner_attempt = (
      `${context.repo.owner}/${context.repo.repo}:${runningRunId}:` +
      `${context.runAttempt || process.env.GITHUB_RUN_ATTEMPT || '1'}`
    ).toLowerCase();
  } else {
    delete preservedState.running_owner_attempt;
  }
  if (suggestedFocus?.text) {
    preservedState.current_focus = suggestedFocus.text;
    preservedState.current_focus_set_at = new Date().toISOString();
  }

  summaryLines.push('', formatStateComment(preservedState));
  const body = summaryLines.join('\n');

  if (commentId && !migrateSummaryWriter) {
    await github.rest.issues.updateComment({
      owner: context.repo.owner,
      repo: context.repo.repo,
      comment_id: commentId,
      body,
    });
    if (core) core.info(`Updated summary comment ${commentId} with running status`);
  } else {
    const { data } = await github.rest.issues.createComment({
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: prNumber,
      body,
    });
    if (core) core.info(`Created summary comment ${data.id} with running status`);
  }
}

/**
 * Analyze commits and files changed to infer which tasks may have been completed.
 * Uses keyword matching and file path analysis to suggest task completions.
 * @param {object} params - Parameters
 * @param {object} params.github - GitHub API client
 * @param {object} params.context - GitHub Actions context
 * @param {number} params.prNumber - PR number
 * @param {string} params.baseSha - Base SHA to compare from
 * @param {string} params.headSha - Head SHA to compare to
 * @param {string} params.taskText - The raw task/acceptance text from PR body
 * @param {object} [params.core] - Optional core for logging
 * @returns {Promise<{matches: Array<{task: string, reason: string, confidence: string}>, summary: string}>}
 */
async function analyzeTaskCompletion({ github: rawGithub, context, prNumber, baseSha, headSha, taskText, core, pr }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, task: KEEPALIVE_TASK });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const matches = [];
  const log = (msg) => core?.info?.(msg) || console.log(msg);

  if (!context?.repo?.owner || !context?.repo?.repo) {
    log('Skipping task analysis: missing repo context.');
    return { matches, summary: 'Missing repo context for task analysis' };
  }

  if (!taskText || !baseSha || !headSha) {
    log('Skipping task analysis: missing task text or commit range.');
    return { matches, summary: 'Insufficient data for task analysis' };
  }

  // Get commits between base and head
  let commits = [];
  try {
    const { data } = await github.rest.repos.compareCommits({
      owner: context.repo.owner,
      repo: context.repo.repo,
      base: baseSha,
      head: headSha,
    });
    commits = data.commits || [];
  } catch (error) {
    log(`Failed to get commits: ${error.message}`);
    return { matches, summary: `Failed to analyze: ${error.message}` };
  }

  // Get files changed
  let filesChanged = [];
  try {
    const files = await fetchPrFilesCached({ github, context, prNumber, core });
    filesChanged = files.map(f => f.filename);
  } catch (error) {
    log(`Failed to get files: ${error.message}`);
  }

  // Parse tasks into individual items
  const taskLines = taskText.split('\n')
    .map(line => {
      const match = line.match(/^\s*(?:[-*+]|\d+[.)])\s*\[\s*\]\s*(.+)$/);
      return match ? match[1].trim() : null;
    })
    .filter(Boolean);

  log(`Analyzing ${commits.length} commits against ${taskLines.length} unchecked tasks`);

  // Common action synonyms for better matching
  const SYNONYMS = {
    add: ['create', 'implement', 'introduce', 'build'],
    create: ['add', 'implement', 'introduce', 'build'],
    implement: ['add', 'create', 'build'],
    fix: ['repair', 'resolve', 'correct', 'patch'],
    update: ['modify', 'change', 'revise', 'edit'],
    remove: ['delete', 'drop', 'eliminate'],
    test: ['tests', 'testing', 'spec', 'specs'],
    config: ['configuration', 'settings', 'configure'],
    doc: ['docs', 'documentation', 'document'],
  };

  // Helper to split camelCase/PascalCase into words
  function splitCamelCase(str) {
    return str
      .replace(/([a-z])([A-Z])/g, '$1 $2')
      .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
      .toLowerCase()
      .split(/[\s_-]+/)
      .filter(w => w.length > 2);
  }

  // Build keyword map from commits
  const commitKeywords = new Set();
  const commitMessages = commits
    .map(c => c.commit.message.toLowerCase())
    .join(' ');

  // Extract meaningful words from commit messages
  const words = commitMessages.match(/\b[a-z_-]{3,}\b/g) || [];
  words.forEach(w => commitKeywords.add(w));

  // Also split camelCase words from commit messages
  const camelWords = commits
    .map(c => c.commit.message)
    .join(' ')
    .match(/[a-zA-Z][a-z]+[A-Z][a-zA-Z]*/g) || [];
  camelWords.forEach(w => splitCamelCase(w).forEach(part => commitKeywords.add(part)));

  // Also extract from file paths
  filesChanged.forEach(f => {
    const parts = f.toLowerCase().replace(/[^a-z0-9_/-]/g, ' ').split(/[\s/]+/);
    parts.forEach(p => p.length > 2 && commitKeywords.add(p));
    // Extract camelCase from file names
    const fileName = f.split('/').pop() || '';
    splitCamelCase(fileName.replace(/\.[^.]+$/, '')).forEach(w => commitKeywords.add(w));
  });

  // Add synonyms for all commit keywords
  const expandedKeywords = new Set(commitKeywords);
  for (const keyword of commitKeywords) {
    const synonymList = SYNONYMS[keyword];
    if (synonymList) {
      synonymList.forEach(syn => expandedKeywords.add(syn));
    }
  }

  // Build module-to-test-file map for better test task matching
  // e.g., tests/test_adapter_base.py -> ["adapter", "base", "adapters"]
  const testFileModules = new Map();
  filesChanged.forEach(f => {
    const match = f.match(/tests\/test_([a-z_]+)\.py$/i);
    if (match) {
      const moduleParts = match[1].toLowerCase().split('_');
      // Add both singular and plural forms, plus the full module name
      const modules = [...moduleParts];
      moduleParts.forEach(p => {
        if (!p.endsWith('s')) modules.push(p + 's');
        if (p.endsWith('s')) modules.push(p.slice(0, -1));
      });
      modules.push(match[1]); // full module name like "adapter_base"
      testFileModules.set(f, modules);
    }
  });

  function extractIssueNumber(task) {
    const match = task.match(/#(\d+)|issues\/(\d+)|pull\/(\d+)/i);
    return match ? (match[1] || match[2] || match[3]) : null;
  }

  const issuePatternCache = new Map();
  const buildIssuePattern = (issueNumber) => {
    if (!issueNumber) {
      return null;
    }
    if (!issuePatternCache.has(issueNumber)) {
      issuePatternCache.set(issueNumber, new RegExp(`\\b${issueNumber}\\b`));
    }
    return issuePatternCache.get(issueNumber);
  };

  const issueMatchesText = (pattern, value) => {
    if (!pattern) {
      return false;
    }
    return pattern.test(String(value || ''));
  };

  // Match tasks to commits/files
  for (const task of taskLines) {
    const taskLower = task.toLowerCase();
    const taskWords = taskLower.match(/\b[a-z_-]{3,}\b/g) || [];
    const isTestTask = /\b(test|tests|unit\s*test|coverage)\b/i.test(task);
    const issueNumber = extractIssueNumber(task);
    const issuePattern = buildIssuePattern(issueNumber);
    let strippedIssueTask = task
      .replace(/\[[^\]]*\]\(([^)]+)\)/g, '$1')
      .replace(/https?:\/\/\S+/gi, '');

    // Remove the specific issue reference if pattern exists
    if (issuePattern) {
      strippedIssueTask = strippedIssueTask.replace(issuePattern, '');
    }

    strippedIssueTask = strippedIssueTask
      .replace(/#\d+/g, '') // Remove only #number patterns
      .replace(/[\[\]().]/g, '')
      .trim();
    const isIssueOnlyTask = Boolean(issuePattern) && strippedIssueTask === '';

    // Calculate overlap score using expanded keywords (with synonyms)
    const matchingWords = taskWords.filter(w => expandedKeywords.has(w));
    const score = taskWords.length > 0 ? matchingWords.length / taskWords.length : 0;

    // Extract explicit file references from task (e.g., `filename.js` or filename.test.js)
    const fileRefs = taskLower.match(/`([^`]+\.[a-z]+)`|([a-z0-9_./-]+(?:\.test)?\.(?:js|ts|py|yml|yaml|md))/g) || [];
    const cleanFileRefs = fileRefs.map(f => f.replace(/`/g, '').toLowerCase());

    // Check for explicit file creation (high confidence if exact file was created)
    const exactFileMatch = cleanFileRefs.some(ref => {
      // Normalize relative path references (e.g., ./src/config.md -> src/config.md)
      const normalizedRef = ref.replace(/^\.\//, '');
      const refBase = normalizedRef.split('/').pop(); // Get just filename
      const hasFolder = normalizedRef.includes('/');
      return filesChanged.some(f => {
        const fBase = f.split('/').pop().toLowerCase();
        // When task names a path with folder, require changed file ends with that path.
        // Compare the bare name only when the task names no folder.
        if (hasFolder) {
          return f.toLowerCase().endsWith(normalizedRef);
        }
        return fBase === refBase || f.toLowerCase().endsWith(normalizedRef);
      });
    });


    // Special check for test tasks: match module references to test files
    // e.g., "Add unit tests for `adapters/` module" should match tests/test_adapter_base.py
    let testModuleMatch = false;
    if (isTestTask) {
      // Extract module references from task (e.g., `adapters/`, `etl/`)
      const moduleRefs = taskLower.match(/`([a-z_\/]+)`|for\s+([a-z_]+)\s+module/gi) || [];
      const cleanModuleRefs = moduleRefs.map(m => m.replace(/[`\/]/g, '').toLowerCase().trim())
        .flatMap(m => [m, m.replace(/s$/, ''), m + 's']); // singular/plural

      for (const [testFile, modules] of testFileModules.entries()) {
        if (cleanModuleRefs.some(ref => modules.some(mod => mod.includes(ref) || ref.includes(mod)))) {
          testModuleMatch = true;
          break;
        }
      }
    }

    // Check for specific file mentions — require task-specific references, not
    // just any shared keyword appearing somewhere in a file path.  The previous
    // loose check (any task word in any file path) caused false positives like
    // a task mentioning "test" matching any file under tests/.
    const fileMatch = filesChanged.some(f => {
      const fLower = f.toLowerCase();
      // Require at least 2 distinct task keywords in the file path,
      // or an explicit file reference from the task text.
      const pathMatchCount = taskWords.filter(w => w.length > 3 && fLower.includes(w)).length;
      const hasExplicitRef = cleanFileRefs.some(ref => fLower.includes(ref));
      return hasExplicitRef || pathMatchCount >= 2;
    });

    // Check for specific commit message matches — require a meaningful
    // substring (multiple words or a long keyword), not a single short word.
    const commitMatch = commits.some(c => {
      const msg = c.commit.message.toLowerCase();
      const substantiveMatches = taskWords.filter(w => w.length > 4 && msg.includes(w));
      return substantiveMatches.length >= 2;
    });

    let confidence = 'low';
    let reason = '';

    // Exact file match is very high confidence
    if (isIssueOnlyTask) {
      if (!pr) {
        core.warning('analyzeTaskCompletion: pr parameter is undefined');
      }
      const prTitle = pr?.title;
      const prRef = pr?.head?.ref;
      const prMatch = issueMatchesText(issuePattern, prTitle) || issueMatchesText(issuePattern, prRef);
      const commitIssueMatch = commits.some(c => issueMatchesText(issuePattern, c.commit?.message));
      const fileIssueMatch = filesChanged.some(f => issueMatchesText(issuePattern, f));
      if (prMatch || commitIssueMatch || fileIssueMatch) {
        const reasonParts = [];
        if (prMatch) {
          reasonParts.push('PR title/branch');
        }
        if (commitIssueMatch) {
          reasonParts.push('commit message');
        }
        if (fileIssueMatch) {
          reasonParts.push('file path');
        }
        reason = `Issue ${issueNumber} matched ${reasonParts.join(', ')}`;
        matches.push({ task, reason, confidence: 'high' });
        continue;
      }
    }

    if (exactFileMatch) {
      confidence = 'high';
      const matchedFile = cleanFileRefs.find(ref => filesChanged.some(f => f.toLowerCase().includes(ref)));
      reason = `Exact file created: ${matchedFile}`;
      matches.push({ task, reason, confidence });
    } else if (isTestTask && testModuleMatch) {
      confidence = 'high';
      reason = 'Test file created matching module reference';
      matches.push({ task, reason, confidence });
    } else if (score >= 0.50 && matchingWords.length >= 2 && (fileMatch || commitMatch)) {
      // Require >=50% keyword overlap AND at least 2 matching words to avoid
      // single-word false positives.  Previous threshold of 0.35 was too loose.
      confidence = 'high';
      reason = `${Math.round(score * 100)}% keyword match (${matchingWords.length} words), ${fileMatch ? 'file match' : 'commit match'}`;
      matches.push({ task, reason, confidence });
    } else if (score >= 0.40 && matchingWords.length >= 2 && fileMatch) {
      // File match with substantial keyword overlap (raised from 0.25)
      confidence = 'high';
      reason = `${Math.round(score * 100)}% keyword match (${matchingWords.length} words) with file match`;
      matches.push({ task, reason, confidence });
    } else if (score >= 0.3 && matchingWords.length >= 2) {
      confidence = 'medium';
      reason = `${Math.round(score * 100)}% keyword match (${matchingWords.length} words)${fileMatch ? ', file touched' : ''}`;
      matches.push({ task, reason, confidence });
    }
  }

  const summary = matches.length > 0
    ? `Found ${matches.length} potential task completion(s): ${matches.filter(m => m.confidence === 'high').length} high, ${matches.filter(m => m.confidence === 'medium').length} medium confidence`
    : 'No clear task matches found in commits';

  log(summary);
  return { matches, summary };
}

/**
 * Auto-reconcile task checkboxes in PR body based on commit analysis.
 * Updates the PR body to check off tasks that appear to be completed.
 * @param {object} params - Parameters
 * @param {object} params.github - GitHub API client
 * @param {object} params.context - GitHub Actions context
 * @param {number} params.prNumber - PR number
 * @param {string} params.baseSha - Base SHA (before agent work)
 * @param {string} params.headSha - Head SHA (after agent work)
 * @param {string[]} [params.llmCompletedTasks] - Tasks marked complete by LLM analysis
 * @param {object} [params.core] - Optional core for logging
 * @returns {Promise<{updated: boolean, tasksChecked: number, details: string}>}
 */
// Section labels issue_scope_parser.js accepts (its SECTION_DEFS aliases), bare, as `Label:`, or bold.
const RECONCILE_SECTION_HEADING_LABELS = new Set([
  'scope', 'issue scope', 'why', 'background', 'context', 'overview',
  'tasks', 'task', 'task list', 'implementation', 'implementation notes', 'to do', 'todo', 'to-do',
  'acceptance criteria', 'acceptance', 'definition of done', 'done criteria',
]);

// ATX headings keep their level; bold/underline, `Label:`, and bare section labels count as level 2.
// Any other bold line is a subheading (level 7): it can never end an acceptance section.
function parseReconcileHeading(line) {
  const atx = parseHeading(line);
  if (atx !== null) return atx;
  const bold = line.match(/^\s*(?:\*\*|__)(.+?)(?:\*\*|__)\s*:?\s*$/);
  if (bold && bold[1].trim()) {
    const title = bold[1].trim().replace(/\s*:\s*$/, '');
    return { level: RECONCILE_SECTION_HEADING_LABELS.has(title.toLowerCase()) ? 2 : 7, title };
  }
  const plain = String(line || '').trim().replace(/\s*:\s*$/, '').trim();
  if (plain && RECONCILE_SECTION_HEADING_LABELS.has(plain.toLowerCase())) {
    return { level: 2, title: plain };
  }
  return null;
}

async function autoReconcileTasks({ github: rawGithub, context, prNumber, baseSha, headSha, llmCompletedTasks, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, task: KEEPALIVE_TASK });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const log = (msg) => core?.info?.(msg) || console.log(msg);
  const sources = { llm: 0, commit: 0 };

  if (!context?.repo?.owner || !context?.repo?.repo || !prNumber) {
    log('Skipping reconciliation: missing repo context or PR number.');
    return {
      updated: false,
      tasksChecked: 0,
      details: 'Missing repo context or PR number',
      sources,
    };
  }

  // Get current PR body
  let pr;
  try {
    pr = await fetchPullRequestCached({ github, context, prNumber, core });
    if (!pr) {
      throw new Error('PR data unavailable');
    }
  } catch (error) {
    log(`Failed to get PR: ${error.message}`);
    return { updated: false, tasksChecked: 0, details: `Failed to get PR: ${error.message}` };
  }

  const sections = parseKeepaliveChecklistSections(pr.body || '');
  // Only auto-reconcile TASK checkboxes, never acceptance criteria.
  // Acceptance criteria must be independently verified — auto-checking them
  // was a key failure mode in PR #228 where criteria were marked met without
  // actual verification. parseKeepaliveChecklistSections also surfaces duplicate
  // unchecked copies of the same task text outside the canonical Tasks heading
  // (issue-body echo); parseScopeTasksAcceptanceSections alone left those at 8/12.
  const taskText = sections.tasks || '';

  if (!taskText) {
    log('Skipping reconciliation: no tasks found in PR body (acceptance criteria excluded from auto-reconciliation).');
    return { updated: false, tasksChecked: 0, details: 'No tasks found in PR body', sources };
  }

  // Build high-confidence matches from multiple sources
  let highConfidence = [];

  // Source 1: LLM analysis (highest priority if available)
  if (llmCompletedTasks && Array.isArray(llmCompletedTasks) && llmCompletedTasks.length > 0) {
    log(`LLM analysis found ${llmCompletedTasks.length} completed task(s)`);
    for (const task of llmCompletedTasks) {
      highConfidence.push({
        task,
        reason: 'LLM session analysis',
        confidence: 'high',
        source: 'llm',
      });
      sources.llm += 1;
    }
  }

  // Source 2: Commit/file analysis (fallback or supplementary)
  const analysis = await analyzeTaskCompletion({
    github, context, prNumber, baseSha, headSha, taskText, core, pr,
  });

  // Add commit-based matches that aren't already covered by LLM
  const llmTasksLower = new Set((llmCompletedTasks || []).map(t => t.toLowerCase()));
  const commitMatches = analysis.matches
    .filter(m => m.confidence === 'high')
    .filter(m => !llmTasksLower.has(m.task.toLowerCase()));

  if (commitMatches.length > 0) {
    log(`Commit analysis found ${commitMatches.length} additional task(s)`);
    for (const match of commitMatches) {
      highConfidence.push({ ...match, source: 'commit' });
      sources.commit += 1;
    }
  }

  if (highConfidence.length === 0) {
    log('No high-confidence task matches to auto-check');
    return {
      updated: false,
      tasksChecked: 0,
      details: analysis.summary + ' (no high-confidence matches for auto-check)',
      sources,
    };
  }

  // Update PR body to check off matched tasks
  let updatedBody = pr.body;
  let checkedCount = 0;
  let llmTasksChecked = 0;

  for (const match of highConfidence) {
    // Escape special regex characters in task text
    const escaped = match.task.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    // Every copy of the task (#2099 echoes), but only the WHOLE task text and never a line in an
    // acceptance section or code fence: a prefix match checked `Add x without regressions` for
    // `Add x` (#2117).
    const pattern = new RegExp(`^(\\s*(?:[-*+]|\\d+[.)])\\s*)\\[\\s*\\](\\s*${escaped}\\s*)$`, 'i');
    let codeFence = null;
    let inHtmlComment = false;
    let acceptanceLevel = null;
    let replaced = false;
    const lines = updatedBody.split('\n');
    for (let index = 0; index < lines.length; index++) {
      const line = lines[index].replace(/\r$/, '');
      if (codeFence === null) {
        // Fence markers inside an open HTML comment are not fences (issue_scope_parser.js).
        const fenceMatch = !inHtmlComment && line.match(/^\s*(`{3,}|~{3,})(.*)$/);
        if (fenceMatch) {
          if (!(fenceMatch[1][0] === '`' && fenceMatch[2].includes('`'))) {
            codeFence = { char: fenceMatch[1][0], length: fenceMatch[1].length };
          }
          continue;
        }
      } else {
        const closeMatch = line.match(/^\s*(`{3,}|~{3,})\s*$/);
        if (closeMatch && closeMatch[1][0] === codeFence.char && closeMatch[1].length >= codeFence.length) {
          codeFence = null;
        }
        continue;
      }
      // Drop <!-- ... --> spans (which may span lines) so commented headings and checkboxes are inert.
      let visibleLine = '';
      let offset = 0;
      while (offset < line.length) {
        if (inHtmlComment) {
          const end = line.indexOf('-->', offset);
          if (end < 0) break;
          inHtmlComment = false;
          offset = end + 3;
        } else {
          const start = line.indexOf('<!--', offset);
          if (start < 0) {
            visibleLine += line.slice(offset);
            break;
          }
          visibleLine += line.slice(offset, start);
          inHtmlComment = true;
          offset = start + 4;
        }
      }
      const heading = parseReconcileHeading(visibleLine);
      if (heading !== null) {
        if (isAcceptanceHeading(visibleLine)) {
          acceptanceLevel = acceptanceLevel === null ? heading.level : Math.min(acceptanceLevel, heading.level);
        } else if (acceptanceLevel !== null && heading.level <= acceptanceLevel) {
          acceptanceLevel = null;
        }
        continue;
      }
      if (acceptanceLevel !== null) continue;
      const visibleMatch = visibleLine.match(pattern);
      // Rewrite only when the visible checkbox sits at the same offset in the original line.
      if (!visibleMatch || !line.startsWith(`${visibleMatch[1]}[`)) continue;
      const cr = lines[index].endsWith('\r') ? '\r' : '';
      const prefix = visibleMatch[1];
      lines[index] = prefix + line.slice(prefix.length).replace(/^\[\s*\]/, '[x]') + cr;
      replaced = true;
    }

    if (replaced) {
      updatedBody = lines.join('\n');
      checkedCount++;
      if (match.source === 'llm') llmTasksChecked++;
      log(`Auto-checked task: ${match.task.slice(0, 50)}... (${match.reason})`);
    }
  }

  if (checkedCount === 0) {
    log('Matched tasks but no checkbox patterns found to update.');
    return {
      updated: false,
      tasksChecked: 0,
      details: 'Tasks matched but patterns not found in body',
      sources,
    };
  }

  // Cascade checked parents to their indented children so that sub-tasks
  // (e.g., "Define scope for: …", "Implement focused slice for: …") are
  // automatically checked when their parent task is marked complete.
  // Count checkboxes *before* cascade using a plain regex so we don't
  // redundantly run cascadeParentCheckboxes inside countCheckboxes.
  const plainCount = (text) => {
    const checked = (text.match(/\[[xX]\]/g) || []).length;
    const total = (text.match(/\[(?:\s|[xX])\]/g) || []).length;
    return { checked, total };
  };
  const beforeCascade = updatedBody;
  updatedBody = cascadeParentCheckboxes(updatedBody);
  const cascadedCounts = countCheckboxes(updatedBody);
  const beforeCounts = plainCount(beforeCascade);
  const cascadedCount = cascadedCounts.checked - beforeCounts.checked;
  if (cascadedCount > 0) {
    log(`Cascaded ${cascadedCount} sub-task checkbox(es) from checked parents`);
    checkedCount += cascadedCount;
  }

  // Update the PR body
  try {
    await github.rest.pulls.update({
      owner: context.repo.owner,
      repo: context.repo.repo,
      pull_number: prNumber,
      body: updatedBody,
    });
    log(`Updated PR body, checked ${checkedCount} task(s)`);
  } catch (error) {
    log(`Failed to update PR body: ${error.message}`);
    return {
      updated: false,
      tasksChecked: 0,
      details: `Failed to update PR: ${error.message}`,
      sources,
    };
  }

  // Build detailed description
  const sourceDesc = [];
  if (sources.llm > 0) sourceDesc.push(`${sources.llm} from LLM analysis`);
  if (sources.commit > 0) sourceDesc.push(`${sources.commit} from commit analysis`);
  const sourceInfo = sourceDesc.length > 0 ? ` (${sourceDesc.join(', ')})` : '';

  return {
    updated: true,
    tasksChecked: checkedCount,
    llmTasksChecked,
    details: `Auto-checked ${checkedCount} task(s)${sourceInfo}: ${highConfidence.map(m => m.task.slice(0, 30) + '...').join(', ')}`,
    sources,
  };
}

/**
 * Pick the agent that verifies an implementing agent's work (Workflows#4041).
 *
 * The verification step must not run on the agent that wrote the code: the same model grading
 * its own work produced false PASS verdicts (PR #228). Resolution order:
 *   1. an explicit repository `verifier_agent`;
 *   2. the implementing agent's registry `independent_verifier` (one agent or a list): when several
 *      are usable one is picked AT RANDOM, so no proven agent is paired one-to-one with a less
 *      proven one;
 *   3. the historical Codex <-> Claude pairing, if unheld (when the implementer is held, the
 *      alternate must be usable);
 *   4. otherwise the proven agents (Codex, Claude) that are usable, picked at random, then the
 *      first other usable agent in registry order;
 *   5. otherwise the unheld implementing agent itself, reported as `none-available` so the caller
 *      can warn, or `capacity-held` to defer if the implementing agent is also held.
 * An alternate whose credentials are absent is never chosen by rules 2 and 4: that would turn a
 * self-verification into a failed round.
 * Automatic selection never chooses an agent the Orchestrator router has shed (`heldAgents`):
 * on 2026-11-30 this step ran Codex ~25 times on nine PRs while the owner's Codex hold was in force,
 * because only intake and agent:auto rotation read the router's capacity export.
 */
function agentHasCredentials(key, env) {
  const flags = env || {};
  if (key === 'claude') {
    return flags.HAS_CLAUDE_AUTH === 'true' || flags.HAS_CLAUDE_OAUTH === 'true';
  }
  return flags[`HAS_${String(key).toUpperCase()}_AUTH`] === 'true';
}

/**
 * Read unavailable pool states from the validated export using the router's
 * precedence. The published state can include an infrastructure, authentication
 * or manual hold. The nested pacing reset alone cannot clear that aggregate state.
 */
function heldAgentsFromRouteWeights(routeWeights, taskTypes = null) {
  const held = new Set();
  if (!routeWeights) return held;

  const { isAgentPoolUnavailable } = require('./agent_delegation_policy.js');
  // Historical callers pass a timestamp as the second argument. Only the
  // export loader checks freshness, so such callers use the default review task.
  const relevantTasks = Array.isArray(taskTypes) ? taskTypes : ['review'];
  const rowsByAgent = new Map();
  for (const taskType of relevantTasks) {
    const ranking = routeWeights.task_types?.[taskType]?.ranking;
    const rankedAgents = new Set();
    for (const row of Array.isArray(ranking) ? ranking : []) {
      const key = normalise(row?.agent).toLowerCase();
      if (!key || rankedAgents.has(key)) continue;
      rankedAgents.add(key);
      if (!rowsByAgent.has(key)) rowsByAgent.set(key, []);
      rowsByAgent.get(key).push(row);
    }
  }
  const candidates = new Set([
    ...Object.keys(routeWeights.capacity || {}),
    ...Object.keys(routeWeights.pools || {}),
    ...Object.keys(routeWeights.pool_capacity || {}),
    ...rowsByAgent.keys(),
  ]);
  for (const name of candidates) {
    const key = name.trim().toLowerCase();
    if (key && isAgentPoolUnavailable(routeWeights, key, rowsByAgent.get(key))) {
      held.add(key);
    }
  }
  return held;
}

function resolveIndependentVerifier({
  agentType,
  configuredVerifier,
  registry,
  env = process.env,
  workflowText = '',
  random = Math.random,
  heldAgents = new Set(),
} = {}) {
  const implementing = normalise(agentType).toLowerCase();
  const explicit = normalise(configuredVerifier).toLowerCase();
  if (explicit) {
    return { agent: explicit, source: 'config' };
  }
  const held = heldAgents instanceof Set ? heldAgents : new Set(heldAgents || []);
  const agents = (registry && registry.agents) || {};
  const usable = (key) => {
    if (!key || key === implementing || held.has(key)) return false;
    const entry = agents[key];
    if (!entry || entry.enabled === false || !entry.runner_workflow) return false;
    if (!entry.capabilities || entry.capabilities.pr_keepalive !== true) return false;
    if (!new RegExp(`^  run-${key}:`, 'm').test(workflowText)) return false;
    return agentHasCredentials(key, env);
  };
  const choose = (keys) => keys[Math.min(keys.length - 1, Math.floor(random() * keys.length))];
  const declaredRaw = agents[implementing] && agents[implementing].independent_verifier;
  // The registry loader reads a flow list (`[a, b]`) as one string, so accept both forms.
  const declaredList = Array.isArray(declaredRaw)
    ? declaredRaw
    : String(declaredRaw || '')
      .replace(/^\s*\[|\]\s*$/g, '')
      .split(',');
  const declared = declaredList
    .map((key) => normalise(key).toLowerCase())
    .filter((key, index, all) => key && all.indexOf(key) === index && usable(key));
  if (declared.length) {
    return { agent: choose(declared), source: declared.length > 1 ? 'registry-random' : 'registry' };
  }
  const implementingHeld = held.has(implementing);
  const historical = { codex: 'claude', claude: 'codex' }[implementing];
  if (historical && (implementingHeld ? usable(historical) : !held.has(historical))) {
    return { agent: historical, source: 'historical' };
  }
  const proven = ['codex', 'claude'].filter(usable);
  if (proven.length) {
    return { agent: choose(proven), source: proven.length > 1 ? 'first-available-random' : 'first-available' };
  }
  const order = Object.keys(agents);
  const pick = order.find((key, index) => order.indexOf(key) === index && usable(key));
  if (pick) {
    return { agent: pick, source: 'first-available' };
  }
  if (implementingHeld) {
    return { agent: '', source: 'capacity-held' };
  }
  return { agent: implementing, source: 'none-available' };
}

module.exports = {
  resolveIndependentVerifier,
  heldAgentsFromRouteWeights,
  classifyCompletion,
  workflowRefusalBlocksHead,
  mergePushRefusedBlocksHead,
  mainChangedWorkflowFilesSinceMergeBase,
  completionProducedWork,
  loadLatestCompletion,
  acceptanceGatePlan,
  resolveAcceptanceMarkdown,
  persistCanonicalAcceptanceBodiesIfNeeded,
  renderDeterministicGates,
  countCheckboxes,
  cascadeParentCheckboxes,
  parseConfig,
  buildTaskAppendix,
  mergeCanonicalAcceptanceSections,
  resolveAppendixAcceptanceSections,
  buildTaskProgressSnapshot,
  extractSourceSection,
  resolvePrNumber,
  resolveGateRun,
  evaluateKeepaliveLoop,
  markAgentRunning,
  updateKeepaliveLoopSummary,
  analyzeTaskCompletion,
  autoReconcileTasks,
  normaliseChecklistSection,
  checkRateLimitStatus,
  postRateLimitNotification,
  hasRecentRateLimitNotification,
  buildKeepaliveRecoveryText,
  normaliseKeepaliveTopology,
  RATE_LIMIT_COMMENT_MARKER,
  appendWorkLogEntry,
  formatWorkLogEntry,
  WORK_LOG_MARKER,
  // Scope enforcement exports (for testing and reuse)
  extractScopePatterns,
  fileMatchesScopePattern,
  validateScopeCompliance,
  buildMetricsRecord,
  buildAuthorityChallengeEvidence,
  parseCapabilityBundlesInput,
  selectEscalationDisposition,
  evaluateDispatchRefusalStop,
  summarizeDispatchRefusedStopsForPullRequests,
  agentRoundRanForZeroActivity,
  isDispatchRefusalRound,
  advanceSourceIssueDetailsState,
  // Rate limit detection for testing
  logContainsRateLimit,
  acceptanceSubprocessEnv,
};
