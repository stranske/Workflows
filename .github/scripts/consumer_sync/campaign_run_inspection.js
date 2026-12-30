'use strict';

// Post-merge observation helper for maint-71 campaign runs (issue #6458).
// The live check is: inspect the next 3 campaign-mode runs of
// maint-71-merge-sync-prs.yml and confirm at least one logs
// `Authorized exact-head fleet commit` while an unfinished non-canary
// delivery is listed as not ready. `gh run list` / `gh run view --log`
// need network and credentials, so the verdict logic lives here as pure
// functions over run-log text and is exercised with fixtures in tests.
// Operators feed real logs via the CLI at the bottom of this file, or run
// it with `--via-gh` to list, select, and download the runs itself.

const AUTHORIZED_LINE = 'Authorized exact-head fleet commit';
const HELD_LINE = 'Fleet commit remains held';
const PREFLIGHT_PREFIX = 'Fleet commit preflight:';
// Rendered by the workflow run-name for campaign-selector dispatches, e.g.
// `Merge Sync PRs [campaign] <continuation>`; other selectors render
// `[candidate]`, `[delivery]`, or `[unscoped]` instead.
const CAMPAIGN_MARKER = '[campaign]';
const WORKFLOW_FILE = 'maint-71-merge-sync-prs.yml';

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
  for (const line of String(logText || '').split(/\r?\n/)) {
    // Real `gh run view --log` lines carry job/step/timestamp prefixes
    // before the summary text, so the `- repo: status` marker is not
    // necessarily at the start of the line.
    const match = line.match(/- ([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+): ([a-z0-9_ -]+)$/);
    if (!match) continue;
    const [, repository, status] = match;
    if (status.startsWith('not delivered')) continue;
    entries.push({ repository, status: status.trim() });
  }
  return entries;
}

function evaluateCampaignRunLog({ logText = '', canaries = [] } = {}) {
  const log = String(logText || '');
  const canarySet = new Set(parseCanaryRepos(canaries));
  const isCampaign = log.includes(PREFLIGHT_PREFIX)
    || log.includes(AUTHORIZED_LINE)
    || log.includes(HELD_LINE);
  const authorized = log.includes(AUTHORIZED_LINE);
  const notReady = parseNotReadyEntries(log);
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

// `gh run list` returns newest first; keep that order and take the first
// `limit` campaign-mode runs, skipping other selectors and scheduled passes.
// A run that is still queued or in progress has no complete log to inspect,
// so when the list carries a status it only counts once completed; older
// completed campaign runs then fill the window instead of an unusable head.
function selectCampaignRuns(runs = [], limit = 3) {
  const selected = [];
  for (const run of Array.isArray(runs) ? runs : []) {
    if (selected.length >= limit) break;
    if (!isCampaignRun(run)) continue;
    if (run.status && String(run.status) !== 'completed') continue;
    selected.push({
      ...run,
      id: run.databaseId ?? run.id ?? run.run_id ?? null,
    });
  }
  return selected;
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
function evaluateGhCampaignInspection({ runListText = '', logsById = {}, canaries = [], limit = 3 } = {}) {
  const selected = selectCampaignRuns(parseGhRunList(runListText), limit);
  const runs = selected.map((run) => ({
    id: run.id,
    logText: logsById instanceof Map ? logsById.get(run.id) || '' : logsById[run.id] || '',
  }));
  return { selectedRunIds: selected.map((run) => run.id), ...evaluateCampaignRuns({ runs, canaries, limit }) };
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
  parseGhRunList,
  evaluateGhCampaignInspection,
};

if (require.main === module) {
  // File mode: node campaign_run_inspection.js --canaries config/consumer_sync_canaries.json run1.log [run2.log ...]
  // Live mode: node campaign_run_inspection.js --canaries config/consumer_sync_canaries.json --via-gh [--limit 3]
  // Exit 0: acceptance met in the inspected campaign runs; 1: not met; 2: usage.
  const fs = require('node:fs');
  const args = process.argv.slice(2);
  const canariesAt = args.indexOf('--canaries');
  if (canariesAt === -1 || !args[canariesAt + 1]) {
    console.error('usage: node campaign_run_inspection.js --canaries <canaries.json> (<run.log>... | --via-gh)');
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
    const listText = execFileSync('gh', [
      'run', 'list', `--workflow=${WORKFLOW_FILE}`, `--limit=${Math.max(limit * 10, 30)}`,
      '--json', 'databaseId,displayTitle,status,conclusion,createdAt,url',
    ], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
    const selected = selectCampaignRuns(parseGhRunList(listText), limit);
    const logsById = {};
    for (const run of selected) {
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
      runListText: listText,
      logsById,
      canaries,
      limit,
    });
  } else {
    const logPaths = args.filter(
      (arg, index) => arg !== '--canaries' && index !== canariesAt + 1,
    );
    if (logPaths.length === 0) {
      console.error('usage: node campaign_run_inspection.js --canaries <canaries.json> (<run.log>... | --via-gh)');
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
