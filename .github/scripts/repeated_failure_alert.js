'use strict';

const STREAK_START = '<!-- streak:start -->';
const STREAK_END = '<!-- streak:end -->';
const REOPEN_WINDOW_MS = 7 * 24 * 60 * 60 * 1000;
const RUN_PAGE_SIZE = 100;
const MAX_RUN_PAGES = 5;

/** @type {Record<string, { workflowFile: string, marker: string, repairScript: string, regressionTestDir: string, acceptanceTestCommand: string }>} */
const WATCHED_WORKFLOWS = {
  'Merge Sync PRs': {
    workflowFile: 'maint-71-merge-sync-prs.yml',
    marker: '<!-- repeated-failure-alert:maint-71-merge-sync-prs.yml -->',
    repairScript: '.github/scripts/consumer_sync/maint71_merge_sync_prs.js',
    regressionTestDir: '.github/scripts/__tests__/',
    acceptanceTestCommand: 'node --test .github/scripts/__tests__/*.test.js',
  },
  'Maint 52 Sync Dev Versions': {
    workflowFile: 'maint-52-sync-dev-versions.yml',
    marker: '<!-- repeated-failure-alert:maint-52-sync-dev-versions.yml -->',
    repairScript: 'scripts/sync_dev_dependencies.py',
    regressionTestDir: 'tests/scripts/',
    acceptanceTestCommand: 'python -m pytest tests/scripts/test_sync_dev_dependencies.py',
  },
};

function formatUtc(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().replace('T', ' ').replace(/\.\d{3}Z$/, ' UTC');
}

function effectiveRunTimeMs(run) {
  const candidates = [run.run_started_at, run.updated_at, run.created_at]
    .map((value) => (value ? new Date(value).getTime() : Number.NaN))
    .filter((value) => !Number.isNaN(value));
  if (!candidates.length) return 0;
  return Math.max(...candidates);
}

function isCountableConclusion(conclusion) {
  return conclusion === 'failure' || conclusion === 'success';
}

function isIgnoredConclusion(conclusion) {
  return conclusion === 'cancelled' || conclusion === 'skipped';
}

/**
 * @param {Array<{ conclusion?: string, head_branch?: string }>} runs newest first
 */
function countFailureStreak(runs) {
  let streak = 0;
  /** @type {typeof runs} */
  const failuresInStreak = [];
  for (const run of runs) {
    if (run.head_branch && run.head_branch !== 'main') {
      continue;
    }
    const conclusion = run.conclusion || '';
    if (isIgnoredConclusion(conclusion)) {
      continue;
    }
    if (!isCountableConclusion(conclusion)) {
      continue;
    }
    if (conclusion === 'success') {
      break;
    }
    streak += 1;
    failuresInStreak.push(run);
  }
  return { streak, failuresInStreak };
}

function buildStreakBlock(failuresOldestFirst) {
  const count = failuresOldestFirst.length;
  const first = failuresOldestFirst[0];
  const newest = failuresOldestFirst[failuresOldestFirst.length - 1];
  const link = (run) => `- ${formatUtc(run.created_at)} — ${run.html_url || run.id}`;
  return [
    STREAK_START,
    '',
    `- **Failures in a row:** ${count}`,
    `- **First failure:** ${link(first)}`,
    `- **Newest failure:** ${link(newest)}`,
    '',
    STREAK_END,
  ].join('\n');
}

function composeIssueBody({ config, workflowName, failuresOldestFirst }) {
  const streak = buildStreakBlock(failuresOldestFirst);
  return [
    '## Why',
    '',
    `\`.github/workflows/${config.workflowFile}\` keeps failing on \`main\`.`,
    '',
    streak,
    '',
    '## Tasks',
    '',
    `- [ ] Read the log of the first and the newest run of \`.github/workflows/${config.workflowFile}\` and name the failing step and message.`,
    `- [ ] Repair the cause in the script that step runs, for example \`${config.repairScript}\`.`,
    `- [ ] Add a regression test under \`${config.regressionTestDir}\` that fails with the input of the failed run.`,
    '',
    '## Acceptance Criteria',
    '',
    `- \`${config.acceptanceTestCommand}\` passes, and the new test fails when the repair is taken out.`,
    `- The next completed run of \`${workflowName}\` on \`main\` ends in success.`,
    '',
    '## Non-Goals',
    '',
    '- Do NOT make the job green by hiding, skipping or ignoring the error.',
    '- Do NOT turn off the workflow or its schedule.',
    '',
    config.marker,
    '',
  ].join('\n');
}

function replaceStreakSection(body, failuresOldestFirst) {
  const startIdx = body.indexOf(STREAK_START);
  const endIdx = body.indexOf(STREAK_END);
  if (startIdx === -1 || endIdx === -1 || endIdx < startIdx) {
    throw new Error('Alert issue body is missing streak markers');
  }
  const streak = buildStreakBlock(failuresOldestFirst);
  return `${body.slice(0, startIdx)}${streak}${body.slice(endIdx + STREAK_END.length)}`;
}

function issueTitle(workflowName) {
  return `${workflowName} failed 3 times in a row or more`;
}

class GitHubRefusalError extends Error {
  constructor(operation, status, message) {
    super(`GitHub API refused ${operation}: ${status} ${message}`);
    this.name = 'GitHubRefusalError';
    this.operation = operation;
    this.status = status;
  }
}

async function withRefusalGuard(operation, fn) {
  try {
    return await fn();
  } catch (err) {
    const status = err?.status || err?.response?.status;
    if (status === 403) {
      throw new GitHubRefusalError(operation, status, err.message || 'Forbidden');
    }
    throw err;
  }
}

/**
 * @param {import('@octokit/rest').Octokit} octokit
 */
async function listMainCompletedRuns(octokit, owner, repo, workflowFile) {
  const wf = await withRefusalGuard('getWorkflow', () =>
    octokit.rest.actions.getWorkflow({ owner, repo, workflow_id: workflowFile }),
  );
  const workflowId = wf.data.id;
  /** @type {Array<any>} */
  const collected = [];
  for (let page = 1; page <= MAX_RUN_PAGES; page += 1) {
    let resp;
    try {
      resp = await withRefusalGuard('listWorkflowRuns', () =>
        octokit.rest.actions.listWorkflowRuns({
          owner,
          repo,
          workflow_id: workflowId,
          branch: 'main',
          per_page: RUN_PAGE_SIZE,
          page,
        }),
      );
    } catch (err) {
      if (err instanceof GitHubRefusalError) {
        // deliberate-break:repeated-failure-alert-403
        throw err;
      }
      throw err;
    }
    const batch = resp.data.workflow_runs || [];
    collected.push(...batch);
    if (batch.length < RUN_PAGE_SIZE) {
      break;
    }
  }
  return collected
    .filter((run) => run.status === 'completed')
    .map((run) => ({
      id: run.id,
      conclusion: run.conclusion,
      head_branch: run.head_branch,
      created_at: run.created_at,
      run_started_at: run.run_started_at,
      updated_at: run.updated_at,
      html_url: run.html_url,
    }))
    .sort((a, b) => effectiveRunTimeMs(b) - effectiveRunTimeMs(a));
}

/**
 * @param {import('@octokit/rest').Octokit} octokit
 */
async function findTrackedIssue(octokit, owner, repo, marker) {
  const q = `repo:${owner}/${repo} ${JSON.stringify(marker)} in:body`;
  const resp = await withRefusalGuard('search.issuesAndPullRequests', () =>
    octokit.rest.search.issuesAndPullRequests({ q }),
  );
  const issues = (resp.data.items || []).filter((item) => !item.pull_request);
  if (!issues.length) {
    return null;
  }
  const open = issues.filter((item) => item.state === 'open');
  const pool = open.length ? open : issues;
  pool.sort((a, b) => (b.updated_at || '').localeCompare(a.updated_at || ''));
  return pool[0];
}

function withinReopenWindow(closedAt, nowMs) {
  if (!closedAt) return false;
  const closedMs = new Date(closedAt).getTime();
  if (Number.isNaN(closedMs)) return false;
  return nowMs - closedMs <= REOPEN_WINDOW_MS;
}

function workflowFileFromPath(workflowPath) {
  const raw = String(workflowPath || '').trim();
  const last = raw.split('/').pop() || '';
  const atIdx = last.indexOf('@');
  return atIdx === -1 ? last : last.slice(0, atIdx);
}

function resolveWatchedWorkflow(input) {
  const raw = String(input || '').trim();
  if (raw && Object.prototype.hasOwnProperty.call(WATCHED_WORKFLOWS, raw)) {
    return { workflowName: raw, config: WATCHED_WORKFLOWS[raw] };
  }
  const file = workflowFileFromPath(raw);
  for (const [name, config] of Object.entries(WATCHED_WORKFLOWS)) {
    if (config.workflowFile === file) {
      return { workflowName: name, config };
    }
  }
  throw new Error(`Unknown watched workflow: ${raw}`);
}

/**
 * Replay alert opens over chronological runs (oldest → newest).
 * @param {Array<{ id: number, conclusion: string, head_branch?: string, created_at: string, html_url?: string }>} runsChronological
 */
function replayAlertOpens(runsChronological) {
  /** @type {Array<{ id: number, created_at: string }>} */
  const opens = [];
  let issueOpen = false;
  for (let i = 0; i < runsChronological.length; i += 1) {
    const slice = runsChronological
      .slice(0, i + 1)
      .slice()
      .sort((a, b) => effectiveRunTimeMs(b) - effectiveRunTimeMs(a));
    const { streak } = countFailureStreak(slice);
    const latestCountable = slice.find((run) => {
      if (run.head_branch && run.head_branch !== 'main') return false;
      const c = run.conclusion || '';
      return isCountableConclusion(c);
    });
    const latestConclusion = latestCountable?.conclusion || '';
    if (latestConclusion === 'success') {
      issueOpen = false;
      continue;
    }
    if (streak >= 3 && !issueOpen) {
      opens.push({ id: runsChronological[i].id, created_at: runsChronological[i].created_at });
      issueOpen = true;
    }
  }
  return opens;
}

/**
 * @typedef {object} ProcessResult
 * @property {'opened'|'updated'|'closed'|'none'|'refused'} action
 * @property {number} [issue]
 * @property {number} streak
 * @property {string} [message]
 */

/**
 * @param {object} params
 * @param {import('@octokit/rest').Octokit} params.octokit
 * @param {string} params.owner
 * @param {string} params.repo
 * @param {string} [params.workflowName] plain name (legacy) or workflow path
 * @param {string} [params.workflowPath] workflow_run.path, e.g. .github/workflows/<file>[@ref]
 * @param {string} [params.workflowFile]
 * @param {number} [params.nowMs]
 */
async function processRepeatedFailureAlert({
  octokit,
  owner,
  repo,
  workflowName,
  workflowPath,
  workflowFile,
  nowMs = Date.now(),
}) {
  const input = workflowPath || workflowFile || workflowName || '';
  const resolved = resolveWatchedWorkflow(input);
  const config = resolved.config;
  workflowName = resolved.workflowName;

  const runs = await listMainCompletedRuns(octokit, owner, repo, config.workflowFile);
  const { streak, failuresInStreak } = countFailureStreak(runs);
  const failuresOldestFirst = failuresInStreak.slice().reverse();

  if (streak === 0) {
    console.log(`0 failures in a row for ${workflowName}`);
    const tracked = await findTrackedIssue(octokit, owner, repo, config.marker);
    if (tracked && tracked.state === 'open') {
      await withRefusalGuard('issues.update', () =>
        octokit.rest.issues.update({
          owner,
          repo,
          issue_number: tracked.number,
          state: 'closed',
          state_reason: 'completed',
        }),
      );
      return { action: 'closed', issue: tracked.number, streak: 0 };
    }
    return { action: 'none', streak: 0 };
  }

  if (streak < 3) {
    console.log(`${streak} failures in a row for ${workflowName} (alert threshold is 3)`);
    return { action: 'none', streak };
  }

  const title = issueTitle(workflowName);
  let tracked = await findTrackedIssue(octokit, owner, repo, config.marker);
  if (!tracked) {
    const created = await withRefusalGuard('issues.create', () =>
      octokit.rest.issues.create({
        owner,
        repo,
        title,
        labels: ['priority:high'],
        body: composeIssueBody({ config, workflowName, failuresOldestFirst }),
      }),
    );
    return { action: 'opened', issue: created.data.number, streak };
  }

  if (tracked.state === 'closed') {
    if (!withinReopenWindow(tracked.closed_at, nowMs)) {
      const created = await withRefusalGuard('issues.create', () =>
        octokit.rest.issues.create({
          owner,
          repo,
          title,
          labels: ['priority:high'],
          body: composeIssueBody({ config, workflowName, failuresOldestFirst }),
        }),
      );
      return { action: 'opened', issue: created.data.number, streak };
    }
    await withRefusalGuard('issues.update', () =>
      octokit.rest.issues.update({
        owner,
        repo,
        issue_number: tracked.number,
        state: 'open',
        state_reason: 'reopened',
        body: replaceStreakSection(tracked.body || composeIssueBody({ config, workflowName, failuresOldestFirst }), failuresOldestFirst),
      }),
    );
    return { action: 'opened', issue: tracked.number, streak };
  }

  const updatedBody = replaceStreakSection(
    tracked.body || composeIssueBody({ config, workflowName, failuresOldestFirst }),
    failuresOldestFirst,
  );
  await withRefusalGuard('issues.update', () =>
    octokit.rest.issues.update({
      owner,
      repo,
      issue_number: tracked.number,
      body: updatedBody,
    }),
  );
  return { action: 'updated', issue: tracked.number, streak };
}

async function main() {
  const workflowPath =
    process.env.TRIGGERED_WORKFLOW_PATH ||
    process.env.TRIGGERED_WORKFLOW_NAME ||
    process.env.WORKFLOW_PATH ||
    process.env.WORKFLOW_NAME ||
    '';
  if (!workflowPath) {
    console.error('TRIGGERED_WORKFLOW_PATH or TRIGGERED_WORKFLOW_NAME is required');
    process.exitCode = 1;
    return;
  }
  const repoFull = process.env.GITHUB_REPOSITORY || '';
  const [owner, repo] = repoFull.split('/');
  if (!owner || !repo) {
    console.error('GITHUB_REPOSITORY is required');
    process.exitCode = 1;
    return;
  }
  const token = process.env.GITHUB_TOKEN;
  if (!token) {
    console.error('GITHUB_TOKEN is required');
    process.exitCode = 1;
    return;
  }
  const { Octokit } = require('@octokit/rest');
  const octokit = new Octokit({ auth: token });
  try {
    await processRepeatedFailureAlert({ octokit, owner, repo, workflowPath });
  } catch (err) {
    if (err instanceof GitHubRefusalError) {
      console.error(err.message);
      process.exitCode = 1;
      return;
    }
    throw err;
  }
}

if (require.main === module) {
  main().catch((err) => {
    console.error(err);
    process.exitCode = 1;
  });
}

module.exports = {
  WATCHED_WORKFLOWS,
  STREAK_START,
  STREAK_END,
  GitHubRefusalError,
  composeIssueBody,
  countFailureStreak,
  issueTitle,
  listMainCompletedRuns,
  processRepeatedFailureAlert,
  replaceStreakSection,
  resolveWatchedWorkflow,
  workflowFileFromPath,
  replayAlertOpens,
  withRefusalGuard,
};
