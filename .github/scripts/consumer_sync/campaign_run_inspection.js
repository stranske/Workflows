'use strict';

// Post-merge observation helper for maint-71 campaign runs (issue #6458).
// The live check is: inspect the next 3 campaign-mode runs of
// maint-71-merge-sync-prs.yml and confirm at least one logs
// `Authorized exact-head fleet commit` while an unfinished non-canary
// delivery is listed as not ready. `gh run list` / `gh run view --log`
// need network and credentials, so the verdict logic lives here as pure
// functions over run-log text and is exercised with fixtures in tests.
// Operators feed real logs via the CLI at the bottom of this file.

const AUTHORIZED_LINE = 'Authorized exact-head fleet commit';
const HELD_LINE = 'Fleet commit remains held';
const PREFLIGHT_PREFIX = 'Fleet commit preflight:';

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
    canariesReady: authorized && canariesNotReady.length === 0,
    notReady,
    nonCanaryNotReady,
    canariesNotReady,
    satisfiesAcceptance: Boolean(
      isCampaign && authorized && canariesNotReady.length === 0 && nonCanaryNotReady.length > 0,
    ),
    reasons,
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
  parseCanaryRepos,
  parseNotReadyEntries,
  evaluateCampaignRunLog,
  evaluateCampaignRuns,
};

if (require.main === module) {
  // Usage: node campaign_run_inspection.js --canaries config/consumer_sync_canaries.json run1.log [run2.log ...]
  // Exit 0: acceptance met in the inspected campaign runs; 1: not met; 2: usage.
  const fs = require('node:fs');
  const args = process.argv.slice(2);
  const canariesAt = args.indexOf('--canaries');
  const logPaths = args.filter((arg, index) => arg !== '--canaries' && index !== canariesAt + 1);
  if (canariesAt === -1 || !args[canariesAt + 1] || logPaths.length === 0) {
    console.error('usage: node campaign_run_inspection.js --canaries <canaries.json> <run.log>...');
    process.exit(2);
  }
  const canaries = parseCanaryRepos(JSON.parse(fs.readFileSync(args[canariesAt + 1], 'utf8')));
  const result = evaluateCampaignRuns({
    canaries,
    runs: logPaths.map((logPath) => ({ id: logPath, logText: fs.readFileSync(logPath, 'utf8') })),
  });
  console.log(JSON.stringify(result, null, 2));
  process.exit(result.acceptanceMet ? 0 : 1);
}
