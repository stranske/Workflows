'use strict';

// The last read before an auto-merging bot PR arms auto-merge. Maint 77 (catalog baselines) and
// Maint 79 (verifier corpus) share it, so the two gates cannot drift apart.
//
// Why it reads the checks (2026-12-12, stranske/Workflows#5930): the gate demanded
// `mergeStateStatus == CLEAN` and nothing else. Agents Guard starts once per PR event, under both
// `pull_request` and `pull_request_target`; its job concurrency (one group per head SHA,
// cancel-in-progress: false) cancels the waiting duplicates. GitHub rates each check by its latest
// run per check name AND triggering event (measured on #5930: re-running the cancelled
// pull_request_target duplicate left it UNSTABLE; re-running the cancelled pull_request one made it
// CLEAN, with two cancelled pull_request_target duplicates still present). #5930's only
// `pull_request` guard run was a cancelled duplicate, while `guard` passed on that very head under
// `pull_request_target`, so the PR read UNSTABLE for good. #5778 (2026-12-07) had a passing
// `pull_request` guard run and merged. Nothing re-runs the guard, so the old gate could not clear: a
// latch decided by which duplicate the concurrency group happened to cancel. Now an UNSTABLE state
// passes only when every check that is not passing is a cancelled duplicate of a run of the same
// check that passed on the same head, and nothing is pending or failing. Every stop names what held it.

const PASSING_CONCLUSIONS = new Set(['success', 'neutral', 'skipped']);
// Only a run that actually passed can excuse a cancelled duplicate. `skipped`
// stays passing above because GitHub counts a standalone skipped check as
// passing for merge state, but a skipped run never executed, so it cannot
// prove the check passed on this head.
const CANCEL_EXCUSING_CONCLUSIONS = new Set(['success', 'neutral']);

const PR_QUERY = `
  query($owner: String!, $repo: String!, $number: Int!, $cursor: String) {
    repository(owner: $owner, name: $repo) {
      pullRequest(number: $number) {
        headRefOid
        mergeStateStatus
        reviewThreads(first: 100, after: $cursor) {
          pageInfo { hasNextPage endCursor }
          nodes { isResolved isOutdated }
        }
      }
    }
  }
`;

async function readPullRequest({ graphql, owner, repo, number }) {
  let cursor = null;
  let headRefOid = null;
  let mergeStateStatus = null;
  let activeThreads = 0;
  do {
    const data = await graphql(PR_QUERY, { owner, repo, number, cursor });
    const pr = data.repository.pullRequest;
    headRefOid = pr.headRefOid;
    mergeStateStatus = pr.mergeStateStatus;
    activeThreads += pr.reviewThreads.nodes.filter(
      (thread) => !thread.isResolved && !thread.isOutdated,
    ).length;
    cursor = pr.reviewThreads.pageInfo.hasNextPage ? pr.reviewThreads.pageInfo.endCursor : null;
  } while (cursor);
  return { headRefOid, mergeStateStatus, activeThreads };
}

// Check runs (REST `checks.listForRef` with filter 'all', so a re-run's earlier attempts are kept; one
// entry per run) and commit statuses (REST combined
// status, already the latest per context) -> what is pending, failing, or a cancelled duplicate.
function classifyChecks(checkRuns, statuses) {
  const pending = [];
  const failing = [];
  const cancelledDuplicates = [];
  const groups = new Map();
  for (const run of checkRuns || []) {
    const key = `${(run.app && run.app.slug) || ''}/${run.name}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(run);
  }
  for (const runs of groups.values()) {
    const name = runs[0].name;
    // Any unfinished run of the check is work still open on this head, whatever came after it.
    if (runs.some((run) => run.status !== 'completed')) {
      pending.push(name);
      continue;
    }
    // Runs sharing a name can come from distinct suites (workflows or
    // triggering events). Judge each suite by its own latest non-cancelled
    // run so a failing suite is never hidden by a later passing suite, and
    // a cancelled-only suite is excused only when another suite of the same
    // check actually passed on this head (#5930). Runs without check_suite
    // metadata (older fixtures) share one suite, preserving prior behaviour.
    const suites = new Map();
    for (const run of runs) {
      const suiteId = run.check_suite && run.check_suite.id;
      const suiteKey = suiteId == null ? 'missing' : `suite:${suiteId}`;
      if (!suites.has(suiteKey)) suites.set(suiteKey, []);
      suites.get(suiteKey).push(run);
    }
    const suiteStates = [];
    let hasExcusingPass = false;
    for (const suiteRuns of suites.values()) {
      suiteRuns.sort((a, b) => a.id - b.id);
      const nonCancelled = suiteRuns.filter((run) => run.conclusion !== 'cancelled');
      if (!nonCancelled.length) {
        suiteStates.push({ kind: 'all-cancelled', cancelled: suiteRuns.length });
        continue;
      }
      const effective = nonCancelled[nonCancelled.length - 1];
      const cancelledAfter = suiteRuns.filter(
        (run) => run.conclusion === 'cancelled' && run.id > effective.id,
      ).length;
      if (!PASSING_CONCLUSIONS.has(effective.conclusion)) {
        suiteStates.push({ kind: 'failing', cancelledAfter: 0 });
      } else if (CANCEL_EXCUSING_CONCLUSIONS.has(effective.conclusion)) {
        hasExcusingPass = true;
        suiteStates.push({ kind: 'passed', cancelledAfter });
      } else {
        suiteStates.push({ kind: 'skipped', cancelledAfter });
      }
    }
    if (suiteStates.some((suite) => suite.kind === 'failing')) {
      failing.push(name);
      continue;
    }
    let excusedCancelled = 0;
    let unexcused = null;
    for (const suite of suiteStates) {
      if (suite.kind === 'passed') {
        excusedCancelled += suite.cancelledAfter;
      } else if (suite.kind === 'all-cancelled') {
        if (hasExcusingPass) excusedCancelled += suite.cancelled;
        else unexcused = `${name} (every run cancelled)`;
      } else if (suite.kind === 'skipped' && suite.cancelledAfter) {
        if (hasExcusingPass) excusedCancelled += suite.cancelledAfter;
        else unexcused = name;
      }
    }
    if (unexcused) failing.push(unexcused);
    else if (excusedCancelled) cancelledDuplicates.push({ name, cancelled: excusedCancelled });
  }
  for (const status of statuses || []) {
    if (status.state === 'pending') pending.push(status.context);
    else if (status.state !== 'success') failing.push(status.context);
  }
  return { pending, failing, cancelledDuplicates };
}

function listNames(names) {
  const unique = [...new Set(names)];
  const shown = unique.slice(0, 5).join(', ');
  return unique.length > 5 ? `${shown}, +${unique.length - 5} more` : shown;
}

// pr: readPullRequest's result. checks: classifyChecks's result, or null when not read.
function decide(pr, initialHead, checks) {
  if (pr.headRefOid !== initialHead) {
    return { passed: false, reason: `head moved from ${initialHead} to ${pr.headRefOid}` };
  }
  if (pr.activeThreads !== 0) {
    return { passed: false, reason: `${pr.activeThreads} active review thread(s) remain` };
  }
  if (pr.mergeStateStatus === 'CLEAN') {
    return { passed: true, reason: 'merge state CLEAN' };
  }
  if (pr.mergeStateStatus !== 'UNSTABLE' || !checks) {
    return { passed: false, reason: `merge state ${pr.mergeStateStatus}` };
  }
  if (checks.pending.length) {
    return {
      passed: false,
      reason: `UNSTABLE with ${checks.pending.length} check(s) still pending: ${listNames(checks.pending)}`,
    };
  }
  if (checks.failing.length) {
    return { passed: false, reason: `UNSTABLE; not passing: ${listNames(checks.failing)}` };
  }
  if (checks.cancelledDuplicates.length) {
    const held = checks.cancelledDuplicates
      .map(({ name, cancelled }) => `${name} (${cancelled} cancelled after a pass)`)
      .join(', ');
    return {
      passed: true,
      reason: `UNSTABLE only from cancelled duplicates of checks that passed on this head: ${held}`,
    };
  }
  return {
    passed: false,
    reason: 'UNSTABLE though every check on this head passed; the cause is not visible here',
  };
}

async function evaluateMergeGate({
  graphql,
  listCheckRuns,
  listStatuses,
  owner,
  repo,
  number,
  initialHead,
}) {
  const pr = await readPullRequest({ graphql, owner, repo, number });
  let checks = null;
  if (
    pr.headRefOid === initialHead
    && pr.activeThreads === 0
    && pr.mergeStateStatus === 'UNSTABLE'
  ) {
    const [checkRuns, statuses] = await Promise.all([
      listCheckRuns(pr.headRefOid),
      listStatuses(pr.headRefOid),
    ]);
    checks = classifyChecks(checkRuns, statuses);
  }
  return { ...decide(pr, initialHead, checks), head: pr.headRefOid };
}

module.exports = { classifyChecks, decide, evaluateMergeGate, readPullRequest };
