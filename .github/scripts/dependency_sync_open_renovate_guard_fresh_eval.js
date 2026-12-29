// Health 83 fleet signal: open Renovate PRs stuck on a guard fresh-eval failure.
const GUARD_CONTEXT = 'Health 45 Agents Guard / guard';
const FRESH_EVAL_MARKER = 'fresh evaluation required';
const RENOVATE_AUTHORS = new Set(['renovate[bot]', 'app/renovate']);

function isRenovatePull(pr) {
  const author = String(pr?.user?.login || '').toLowerCase();
  const branch = String(pr?.head?.ref || '').toLowerCase();
  return RENOVATE_AUTHORS.has(author) || branch.startsWith('renovate/');
}

function statusTime(status) {
  const time = Date.parse(status?.created_at || '');
  return Number.isFinite(time) ? time : null;
}

// listCommitStatusesForRef returns every historical status, newest first.
// Only the latest guard-context status counts; never fall through to an older one.
function guardFreshEvalFailure(statuses) {
  if (!Array.isArray(statuses)) return null;
  let guardStatuses = statuses.filter((status) => status?.context === GUARD_CONTEXT);
  if (guardStatuses.length === 0) return null;
  if (guardStatuses.every((status) => statusTime(status) !== null)) {
    guardStatuses = [...guardStatuses].sort(
      (a, b) => (statusTime(b) - statusTime(a)) || ((Number(b.id) || 0) - (Number(a.id) || 0)),
    );
  }
  const latest = guardStatuses[0];
  if (latest.state !== 'failure') return null;
  const description = String(latest.description || '');
  return description.includes(FRESH_EVAL_MARKER) ? description : null;
}

async function collectOpenRenovateGuardFreshEval({
  repos,
  withRetry,
  paginateWithRetry,
  listCommitStatusesForRef,
  collectionFailures,
}) {
  const openRenovateGuardFreshEval = [];
  let guardScanIncomplete = false;
  for (const repo of repos) {
    const [owner, name] = repo.includes('/') ? repo.split('/') : [null, repo];
    if (!owner || !name) continue;
    for (let page = 1; ; page += 1) {
      let prPage;
      try {
        prPage = await withRetry((client) => client.rest.pulls.list({
          owner, repo: name, state: 'open', sort: 'updated', direction: 'desc', per_page: 100, page,
        }));
      } catch (error) {
        collectionFailures.push(`${owner}/${name}: open pulls: ${error.message}`);
        guardScanIncomplete = true;
        break;
      }
      for (const pr of prPage.data) {
        if (!isRenovatePull(pr) || !pr.head?.sha) continue;
        try {
          const allStatuses = await paginateWithRetry(
            listCommitStatusesForRef,
            { owner, repo: name, ref: pr.head.sha, per_page: 100 },
          );
          if (!Array.isArray(allStatuses)) {
            collectionFailures.push(`${owner}/${name}#${pr.number}: guard status: incomplete status inventory`);
            guardScanIncomplete = true;
            continue;
          }
          const guardDescription = guardFreshEvalFailure(allStatuses);
          if (guardDescription) {
            openRenovateGuardFreshEval.push({
              repo: `${owner}/${name}`,
              number: pr.number,
              guard_description: guardDescription,
            });
          }
        } catch (error) {
          collectionFailures.push(`${owner}/${name}#${pr.number}: guard status: ${error.message}`);
          guardScanIncomplete = true;
        }
      }
      if (prPage.data.length < 100) break;
    }
  }
  return { results: openRenovateGuardFreshEval, scanComplete: !guardScanIncomplete };
}

module.exports = {
  GUARD_CONTEXT,
  FRESH_EVAL_MARKER,
  isRenovatePull,
  guardFreshEvalFailure,
  collectOpenRenovateGuardFreshEval,
  // Legacy export for backwards compatibility - returns just the results
  collectOpenRenovateGuardFreshEvalLegacy: async ({ repos, withRetry, collectionFailures }) => {
    const { results } = await collectOpenRenovateGuardFreshEval({
      repos,
      withRetry,
      paginateWithRetry: withRetry,
      listCommitStatusesForRef: null,
      collectionFailures,
    });
    return results;
  },
};