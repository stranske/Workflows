'use strict';

// Post-merge observation helper for maint-71 campaign runs (issue #6458).
// The live check is: inspect the next 3 campaign-mode runs of
// maint-71-merge-sync-prs.yml and confirm at least one logs
// `Authorized exact-head fleet commit` while an unfinished non-canary
// delivery is listed as not ready. `gh run list` / `gh run view --log`
// need network and credentials, so the verdict logic lives here as pure
// functions over run-log text and is exercised with fixtures in tests.
// Operators feed real logs via the CLI at the bottom of this file, or run
// it with `--via-gh --since <merge time>` to list, select, and download the
// first campaign runs created on main after that merge.

const AUTHORIZED_LINE = 'Authorized exact-head fleet commit';
const HELD_LINE = 'Fleet commit remains held';
const PREFLIGHT_PREFIX = 'Fleet commit preflight:';
// Rendered by the workflow run-name for campaign-selector dispatches, e.g.
// `Merge Sync PRs [campaign] <continuation>`; other selectors render
// `[candidate]`, `[delivery]`, or `[unscoped]` instead.
const CAMPAIGN_MARKER = '[campaign]';
const WORKFLOW_FILE = 'maint-71-merge-sync-prs.yml';
const DEFAULT_BRANCH = 'main';
const DAY_MS = 24 * 60 * 60 * 1000;
// GitHub returns at most 1000 runs for a filtered run list.
const RUN_LIST_CAP = 1000;

// The text each log line printed, without the `job<TAB>step<TAB>` columns of
// `gh run view --log` and the runner timestamp. Actions also echoes the step
// source into the log, including the messages of branches that never execute,
// so callers must match a message at the START of this text: an echoed line
// starts with a color code or with the surrounding source (`console.log(`).
function printedLines(logText) {
  return String(logText || '').split(/\r?\n/).map((line) => line.replace(
    /^(?:[^\t]*\t[^\t]*\t)?\uFEFF?(?:\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z )?/,
    '',
  ));
}

function parseCanaryRepos(canaryConfig) {
  const entries = Array.isArray(canaryConfig)
    ? canaryConfig
    : canaryConfig?.canaries || [];
  return entries
    .map((entry) => String(typeof entry === 'string' ? entry : entry?.repo || '').trim())
    .filter(Boolean);
}

// Summary lines emitted by formatCampaignCommitSummary for not-ready rows:
// `- stranske/Some-Repo: checks_failed`. Not-delivered lines carry
// `(reason)` and held-authorization lines carry `; owner=`, so both are
// excluded here.
function parseNotReadyEntries(logText) {
  const entries = [];
  for (const line of printedLines(logText)) {
    const match = line.match(/^- ([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+): ([a-z0-9_ -]+)$/);
    if (!match) continue;
    const [, repository, status] = match;
    if (status.startsWith('not delivered')) continue;
    entries.push({ repository, status: status.trim() });
  }
  return entries;
}

function evaluateCampaignRunLog({ logText = '', canaries = [] } = {}) {
  const lines = printedLines(logText);
  const printed = (message) => lines.some((line) => line.startsWith(message));
  const canarySet = new Set(parseCanaryRepos(canaries));
  const held = printed(HELD_LINE);
  const isCampaign = held || printed(PREFLIGHT_PREFIX) || printed(AUTHORIZED_LINE);
  // The step prints exactly one of the two messages; a held line wins.
  const authorized = printed(AUTHORIZED_LINE) && !held;
  const notReady = parseNotReadyEntries(logText);
  const canariesNotReady = notReady.filter((row) => canarySet.has(row.repository));
  const nonCanaryNotReady = notReady.filter((row) => !canarySet.has(row.repository));
  const reasons = [];
  if (!isCampaign) reasons.push('not a campaign-mode run (no fleet-commit preflight)');
  if (isCampaign && !authorized) reasons.push('fleet commit not authorized in this run');
  // An empty canary list (unread or misparsed config) must not read as
  // "every canary ready": with no canaries, every not-ready row looks
  // non-canary and an authorized line alone would pass.
  if (canarySet.size === 0) reasons.push('no canary repositories configured; canaries cannot be verified ready');
  // buildCampaignCommitAuthorization only authorizes when every canary is
  // prepared, merged, or verified no-change, so an Authorized line implies
  // the canaries were ready; a canary in not_ready would contradict it.
  if (canariesNotReady.length > 0) {
    reasons.push(`canary listed as not ready: ${canariesNotReady.map((row) => row.repository).join(', ')}`);
  }
  if (authorized && nonCanaryNotReady.length === 0) {
    reasons.push('no unfinished non-canary delivery listed as not ready');
  }
  return {
    isCampaign,
    authorized,
    // Inferred from `authorized`, per the note above; not read from a
    // separate log field, because the workflow logs none per canary.
    canariesReady: authorized && canarySet.size > 0 && canariesNotReady.length === 0,
    notReady,
    nonCanaryNotReady,
    canariesNotReady,
    satisfiesAcceptance: Boolean(
      isCampaign && authorized && canarySet.size > 0
        && canariesNotReady.length === 0 && nonCanaryNotReady.length > 0,
    ),
    reasons,
  };
}

function runTitle(run) {
  return String(run?.displayTitle || run?.display_title || run?.name || run?.title || '');
}

function isCampaignRun(run) {
  if (runTitle(run).includes(CAMPAIGN_MARKER)) return true;
  const selector = String(run?.active_sync_hash || run?.activeSyncHash || run?.selector || '').trim();
  return selector === 'campaign';
}

function parseSince(since) {
  const time = Date.parse(String(since || ''));
  if (Number.isNaN(time)) throw new Error('a merge cutoff (since) is required, as an ISO 8601 time');
  return time;
}

// The first `limit` campaign-mode runs created on `branch` after the merge at
// `since`, oldest first. Runs without a branch or creation time cannot be
// placed, so they are left out. An unfinished run keeps its place: replacing
// it with a later run would move the window past the runs to be judged.
function selectCampaignRuns(runs = [], { since, branch = DEFAULT_BRANCH, limit = 3 } = {}) {
  const cutoff = parseSince(since);
  return (Array.isArray(runs) ? runs : [])
    .map((run) => ({
      ...run,
      id: run.databaseId ?? run.id ?? run.run_id ?? null,
      createdMs: Date.parse(run.createdAt || run.created_at || ''),
    }))
    .filter((run) => isCampaignRun(run)
      && (run.headBranch || run.head_branch) === branch
      && run.createdMs > cutoff)
    .sort((left, right) => left.createdMs - right.createdMs)
    .slice(0, limit);
}

function isPendingRun(run) {
  return Boolean(run.status) && String(run.status) !== 'completed';
}

// `gh run list` returns newest first and is capped, so one query can miss the
// first runs after an older merge. Walk forward from the cutoff a day at a
// time until the window is full or the present is reached.
// `listWindow(from, to)` returns the runs created between two ISO times.
function collectRunsSince({ since, now = Date.now(), branch = DEFAULT_BRANCH, limit = 3, listWindow }) {
  const runs = new Map();
  for (let from = parseSince(since); from < now; from += DAY_MS) {
    const to = Math.min(from + DAY_MS, now);
    const listed = listWindow(new Date(from).toISOString(), new Date(to).toISOString());
    if (listed.length >= RUN_LIST_CAP) {
      throw new Error(`run list from ${new Date(from).toISOString()} is truncated at ${RUN_LIST_CAP} runs`);
    }
    // Adjacent windows share a boundary, so a run can be listed twice.
    for (const run of listed) runs.set(run.databaseId ?? run.id, run);
    if (selectCampaignRuns([...runs.values()], { since, branch, limit }).length >= limit) break;
  }
  return [...runs.values()];
}

// Accepts `gh run list --json ...` output (an array) or the REST
// `actions/runs` payload (`{ workflow_runs: [...] }`).
function parseGhRunList(text) {
  const parsed = JSON.parse(String(text || ''));
  const runs = Array.isArray(parsed) ? parsed : parsed?.workflow_runs;
  if (!Array.isArray(runs)) throw new Error('run list JSON has no runs array');
  return runs;
}

// Pure glue for the live check: select from a saved run list, look up each
// selected run's log text by id, and evaluate only those runs.
function evaluateGhCampaignInspection({
  runListText = '', logsById = {}, canaries = [], since, branch = DEFAULT_BRANCH, limit = 3,
} = {}) {
  const selected = selectCampaignRuns(parseGhRunList(runListText), { since, branch, limit });
  const runs = selected.filter((run) => !isPendingRun(run)).map((run) => ({
    id: run.id,
    logText: logsById instanceof Map ? logsById.get(run.id) || '' : logsById[run.id] || '',
  }));
  return {
    selectedRunIds: selected.map((run) => run.id),
    pendingRunIds: selected.filter(isPendingRun).map((run) => run.id),
    ...evaluateCampaignRuns({ runs, canaries, limit }),
  };
}

function evaluateCampaignRuns({ runs = [], canaries = [], limit = 3 } = {}) {
  const inspected = [];
  for (const run of runs) {
    if (inspected.length >= limit) break;
    const verdict = evaluateCampaignRunLog({ logText: run.logText, canaries });
    if (!verdict.isCampaign) continue;
    inspected.push({ id: run.id ?? null, ...verdict });
  }
  const satisfying = inspected.find((run) => run.satisfiesAcceptance) || null;
  return {
    inspectedCount: inspected.length,
    inspected,
    satisfyingRunId: satisfying ? satisfying.id : null,
    acceptanceMet: Boolean(satisfying),
  };
}

module.exports = {
  AUTHORIZED_LINE,
  HELD_LINE,
  PREFLIGHT_PREFIX,
  CAMPAIGN_MARKER,
  WORKFLOW_FILE,
  parseCanaryRepos,
  parseNotReadyEntries,
  evaluateCampaignRunLog,
  evaluateCampaignRuns,
  runTitle,
  isCampaignRun,
  selectCampaignRuns,
  collectRunsSince,
  parseGhRunList,
  evaluateGhCampaignInspection,
};

if (require.main === module) {
  // File mode: node campaign_run_inspection.js --canaries config/consumer_sync_canaries.json run1.log [run2.log ...]
  // Live mode: node campaign_run_inspection.js --canaries config/consumer_sync_canaries.json --via-gh --since <merge time, ISO 8601> [--limit 3]
  // File mode judges the logs it is given; the caller picks the runs.
  // Exit 0: acceptance met in the inspected campaign runs; 1: not met; 2: usage.
  const fs = require('node:fs');
  const args = process.argv.slice(2);
  const canariesAt = args.indexOf('--canaries');
  if (canariesAt === -1 || !args[canariesAt + 1]) {
    console.error('usage: node campaign_run_inspection.js --canaries <canaries.json> (<run.log>... | --via-gh --since <ISO time>)');
    process.exit(2);
  }
  const canaries = parseCanaryRepos(JSON.parse(fs.readFileSync(args[canariesAt + 1], 'utf8')));
  let result;
  if (args.includes('--via-gh')) {
    const { execFileSync } = require('node:child_process');
    const limitAt = args.indexOf('--limit');
    const limit = limitAt === -1 ? 3 : Number(args[limitAt + 1]);
    if (!Number.isInteger(limit) || limit < 1) {
      console.error('--limit must be a positive integer');
      process.exit(2);
    }
    const sinceAt = args.indexOf('--since');
    const since = sinceAt === -1 ? '' : args[sinceAt + 1];
    if (Number.isNaN(Date.parse(since))) {
      console.error('--via-gh needs --since <ISO time>: the merge time of the change under inspection');
      process.exit(2);
    }
    const listed = collectRunsSince({
      since,
      limit,
      listWindow: (from, to) => parseGhRunList(execFileSync('gh', [
        'run', 'list', `--workflow=${WORKFLOW_FILE}`, `--branch=${DEFAULT_BRANCH}`,
        `--created=${from}..${to}`, `--limit=${RUN_LIST_CAP}`,
        '--json', 'databaseId,displayTitle,status,conclusion,createdAt,headBranch,url',
      ], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 })),
    });
    const selected = selectCampaignRuns(listed, { since, limit });
    const logsById = {};
    for (const run of selected) {
      if (isPendingRun(run)) continue;
      try {
        logsById[run.id] = execFileSync('gh', ['run', 'view', String(run.id), '--log'], {
          encoding: 'utf8', maxBuffer: 64 * 1024 * 1024,
        });
      } catch (error) {
        // One unavailable log (retention, a just-finished run) must not abort
        // inspection of the remaining campaign runs; it reads as no evidence.
        console.error(`warning: could not download log for run ${run.id}: ${error.message}`);
        logsById[run.id] = '';
      }
    }
    result = evaluateGhCampaignInspection({
      runListText: JSON.stringify(listed),
      since,
      logsById,
      canaries,
      limit,
    });
  } else {
    const logPaths = args.filter(
      (arg, index) => arg !== '--canaries' && index !== canariesAt + 1,
    );
    if (logPaths.length === 0) {
      console.error('usage: node campaign_run_inspection.js --canaries <canaries.json> (<run.log>... | --via-gh --since <ISO time>)');
      process.exit(2);
    }
    result = evaluateCampaignRuns({
      canaries,
      runs: logPaths.map((logPath) => ({ id: logPath, logText: fs.readFileSync(logPath, 'utf8') })),
    });
  }
  console.log(JSON.stringify(result, null, 2));
  process.exit(result.acceptanceMet ? 0 : 1);
}
