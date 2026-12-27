// Health 83 fleet signal: open Renovate PRs stuck on a guard fresh-eval failure.
const GUARD_CONTEXT = 'Health 45 Agents Guard / guard';
const FRESH_EVAL_MARKER = 'fresh evaluation required';
const RENOVATE_AUTHORS = new Set(['renovate[bot]', 'app/renovate']);

function isRenovatePull(pr) {
  const author = String(pr?.user?.login || '').toLowerCase();
  const branch = String(pr?.head?.ref || '').toLowerCase();
  return RENOVATE_AUTHORS.has(author) || branch.startsWith('renovate/');
}

function guardFreshEvalFailure(statuses) {
  if (!Array.isArray(statuses)) return null;
  for (const status of statuses) {
    if (status?.context !== GUARD_CONTEXT || status?.state !== 'failure') continue;
    const description = String(status.description || '');
    if (!description.includes(FRESH_EVAL_MARKER)) continue;
    return description;
  }
  return null;
}

async function collectOpenRenovateGuardFreshEval({ repos, withRetry, collectionFailures }) {
  const openRenovateGuardFreshEval = [];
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
        break;
      }
      for (const pr of prPage.data) {
        if (!isRenovatePull(pr) || !pr.head?.sha) continue;
        try {
          const combined = await withRetry((client) => client.rest.repos.getCombinedStatusForRef({
            owner, repo: name, ref: pr.head.sha, per_page: 100,
          }));
          const guardDescription = guardFreshEvalFailure(combined.data?.statuses);
          if (guardDescription) {
            openRenovateGuardFreshEval.push({
              repo: `${owner}/${name}`,
              number: pr.number,
              guard_description: guardDescription,
            });
          }
        } catch (error) {
          collectionFailures.push(`${owner}/${name}#${pr.number}: guard status: ${error.message}`);
        }
      }
      if (prPage.data.length < 100) break;
    }
  }
  return openRenovateGuardFreshEval;
}

module.exports = {
  GUARD_CONTEXT,
  FRESH_EVAL_MARKER,
  isRenovatePull,
  guardFreshEvalFailure,
  collectOpenRenovateGuardFreshEval,
};
