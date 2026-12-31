'use strict';

function failedJobNamesFromGateJobs(jobs, isFailure) {
  const names = [];
  for (const job of jobs || []) {
    const conclusion = (job.conclusion || job.status || '').toLowerCase();
    if (isFailure(conclusion)) {
      names.push(String(job.name || ''));
    }
  }
  return names;
}

function isFormatterOnlyFailedJobs(failedJobNames) {
  const ffIsSummary = (n) => {
    const v = String(n || '').trim().toLowerCase();
    return v === 'summary' || v.endsWith('/ summary');
  };
  const ffIsLint = (n) => {
    const v = String(n || '').trim().toLowerCase();
    return v.endsWith('lint-format') || v.endsWith('lint-ruff');
  };
  const ffNonSummary = failedJobNames.filter((n) => !ffIsSummary(n));
  return ffNonSummary.length > 0 && ffNonSummary.every(ffIsLint);
}

/**
 * Yield to autofix.yml on lint-only Gate failures before agent escalation.
 * Returns { waited_ms, hit, new_head } when the wait runs; null when skipped.
 */
async function maybeWaitForFormatterFirst(context) {
  const {
    github,
    withRetry,
    paginateWithRetry,
    core,
    fs,
    owner,
    repo,
    prNumber,
    headSha,
    gateWorkflowId,
    failedJobNames,
    isLocalLoopOwned,
    isAgentsPaused,
    process: proc = process,
  } = context;

  if (!isFormatterOnlyFailedJobs(failedJobNames)) {
    return null;
  }

  const ffMaxWaitMs = Math.max(0, Number(proc.env.FORMATTER_FIRST_MAX_WAIT_MS || 300000) || 0);
  const ffPollMs = Math.max(1, Number(proc.env.FORMATTER_FIRST_POLL_MS || 30000) || 30000);
  if (ffMaxWaitMs <= 0) {
    return null;
  }

  const appendSummary = async (line) => {
    try {
      if (proc.env.GITHUB_STEP_SUMMARY) {
        fs.appendFileSync(proc.env.GITHUB_STEP_SUMMARY, `${line}\n`);
      } else if (core.summary && typeof core.summary.addRaw === 'function') {
        await core.summary.addRaw(`${line}\n`).addEOL().write();
      }
    } catch (e) {
      core.warning(`Formatter-first summary write failed: ${e.message}`);
    }
  };

  const ffStarted = Date.now();
  let ffHit = false;
  let ffHead = headSha;

  const pollOnce = async () => {
    let cur = '';
    try {
      const lp = await withRetry((client) =>
        client.rest.pulls.get({ owner, repo, pull_number: prNumber }));
      cur = String(lp.data?.head?.sha || '');
    } catch (e) {
      core.warning(`Formatter-first head check failed: ${e.message}`);
      return false;
    }
    if (!cur || cur === headSha) {
      return false;
    }
    ffHead = cur;
    try {
      const gr = await paginateWithRetry(github.rest.actions.listWorkflowRuns, {
        owner,
        repo,
        workflow_id: gateWorkflowId,
        head_sha: cur,
        per_page: 20,
      });
      if (Array.isArray(gr) && gr.length > 0) {
        return true;
      }
    } catch (e) {
      core.warning(`Formatter-first Gate check failed: ${e.message}`);
    }
    return false;
  };

  while (Date.now() - ffStarted < ffMaxWaitMs) {
    if (await pollOnce()) {
      ffHit = true;
      break;
    }
    const remaining = ffMaxWaitMs - (Date.now() - ffStarted);
    if (remaining <= 0) {
      break;
    }
    await new Promise((r) => setTimeout(r, Math.min(ffPollMs, remaining)));
  }

  const ffWaitedMs = Date.now() - ffStarted;
  if (ffHit) {
    const line =
      `formatter_first: waited ${ffWaitedMs}ms; head moved ${headSha} -> ${ffHead}; ` +
      'Gate exists for new head; agent not started.';
    core.info(line);
    await appendSummary(line);
    return { waited_ms: ffWaitedMs, hit: true, new_head: ffHead };
  }

  try {
    const fresh = await withRetry((client) =>
      client.rest.pulls.get({ owner, repo, pull_number: prNumber }));
    const freshLabels = Array.isArray(fresh.data?.labels)
      ? fresh.data.labels.map((l) => (l?.name || '').toLowerCase()).filter(Boolean)
      : [];
    if (!fresh.data || fresh.data.state !== 'open' || fresh.data.draft) {
      return { waited_ms: ffWaitedMs, hit: false, eligibility_stop: 'pr_not_open_after_wait' };
    }
    // Failed jobs and appendix describe headSha; the worker checks out the live branch.
    const freshHead = String(fresh.data.head?.sha || '');
    if (freshHead !== headSha) {
      const line =
        `formatter_first: waited ${ffWaitedMs}ms; head moved ${headSha} -> ${freshHead || 'unknown'}; ` +
        'no Gate found for new head; agent not started.';
      core.info(line);
      await appendSummary(line);
      return { waited_ms: ffWaitedMs, hit: false, eligibility_stop: 'head_changed_after_wait' };
    }
    const configMatch = String(fresh.data.body || '').match(/autofix\s*:\s*(true|false)/i);
    if (configMatch?.[1].toLowerCase() === 'false') {
      return { waited_ms: ffWaitedMs, hit: false, eligibility_stop: 'autofix_disabled' };
    }
    if (isLocalLoopOwned(freshLabels)) {
      return { waited_ms: ffWaitedMs, hit: false, eligibility_stop: 'local_loop' };
    }
    if (isAgentsPaused(freshLabels)) {
      return { waited_ms: ffWaitedMs, hit: false, eligibility_stop: 'agents_paused' };
    }
  } catch (e) {
    core.warning(`Formatter-first eligibility recheck failed: ${e.message}`);
    return { waited_ms: ffWaitedMs, hit: false, eligibility_stop: 'eligibility_recheck_failed' };
  }

  const line = `formatter_first: waited ${ffWaitedMs}ms; no formatter hit; continuing.`;
  core.info(line);
  await appendSummary(line);
  return { waited_ms: ffWaitedMs, hit: false };
}

module.exports = {
  failedJobNamesFromGateJobs,
  isFormatterOnlyFailedJobs,
  maybeWaitForFormatterFirst,
};