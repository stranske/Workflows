'use strict';

const fs = require('fs');
const path = require('path');
const { ensureRateLimitWrapped } = require('./github-rate-limited-wrapper.js');

async function resolveRecoveryHead(github, { owner, repo }, run, pr, core) {
  const evaluated = run.head_sha?.trim();
  if (!evaluated || !run.id || !run.run_attempt) return '';
  const authored = pr?.head?.sha?.trim();
  if (!authored || authored === evaluated) return evaluated;

  // A workflow_run PR association can advance after Gate starts. The exact
  // evaluated merge may identify its authored head through its two parents.
  const base = pr.base?.sha;
  if (!base) return '';
  try {
    const { data } = await github.rest.repos.getCommit({ owner, repo, ref: evaluated });
    const parents = data?.parents || [];
    if (data?.sha === evaluated && parents.length === 2
      && parents[0].sha === base && parents[1].sha === authored) return authored;
  } catch (error) {
    core.warning(`Unable to verify the originating Gate commit: ${error.message}`);
  }
  return '';
}

const { extractIssueNumberFromPull } = require('./source_context.js');
const { extractAnchoredMetadata, upsertAnchoredComment } = require('./comment-dedupe.js');

const BLOCKER_FAILED_CONCLUSIONS = new Set([
  'failure', 'cancelled', 'timed_out', 'action_required', 'startup_failure',
]);
const MAX_FAILED_JOB_LOGS = 12;
const MAX_BLOCKER_JOB_LOGS = 5;
const BLOCKER_API_CALL_BUDGET = 18;
const MAX_JOB_LOG_BYTES = 8 * 1024 * 1024;
const GATE_BLOCKER_ANCHOR = /<!--\s*gate-blocker:([^>]*)-->/i;
const GATE_BLOCKER_FALLBACK = '<!-- gate-blocker:';
const GATE_WORKFLOW_PATH = '.github/workflows/pr-00-gate.yml';

function coreRecordingOutputs(core) {
  const recorded = {};
  return new Proxy(core, {
    get(target, prop) {
      if (prop === 'setOutput') {
        return (name, value) => {
          recorded[name] = String(value ?? '');
          return target.setOutput(name, value);
        };
      }
      if (prop === 'getOutput') {
        return (name) => (Object.prototype.hasOwnProperty.call(recorded, name) ? recorded[name] : '');
      }
      const value = target[prop];
      return typeof value === 'function' ? value.bind(target) : value;
    },
  });
}

// Collect the records the "Why this pull request is not merged" section needs:
// the masked log of each failed job (written to files, referenced by
// `log_file`), the head's commit statuses, check runs outside this Gate run,
// and the pull request's mergeable state. Every lookup is best effort.
async function collectBlockerData({
  github, owner, repo, headSha, prNumber, collected, core, logsDir,
  excludedJobIds = null, selfJobName = '', maxFailedJobLogs = MAX_FAILED_JOB_LOGS,
}) {
  const gateJobIds = new Set(excludedJobIds || []);
  const failedJobs = [];
  for (const entry of collected) {
    for (const job of entry.jobs || []) {
      if (job?.id) gateJobIds.add(job.id);
      if (job?.id && BLOCKER_FAILED_CONCLUSIONS.has(String(job.conclusion || '').toLowerCase())) {
        failedJobs.push(job);
      }
    }
  }

  if (failedJobs.length && github.rest.actions?.downloadJobLogsForWorkflowRun) {
    fs.mkdirSync(logsDir, { recursive: true });
    const logLimit = Math.max(0, Number(maxFailedJobLogs) || MAX_FAILED_JOB_LOGS);
    for (const job of failedJobs.slice(0, logLimit)) {
      try {
        const { data } = await github.rest.actions.downloadJobLogsForWorkflowRun({
          owner, repo, job_id: job.id,
        });
        let text = typeof data === 'string' ? data : Buffer.from(data || '').toString('utf8');
        if (text.length > MAX_JOB_LOG_BYTES) text = text.slice(0, MAX_JOB_LOG_BYTES);
        const logFile = path.resolve(logsDir, `${job.id}.log`);
        fs.writeFileSync(logFile, text, 'utf8');
        job.log_file = logFile;
      } catch (error) {
        core.warning(`Failed to download the log of job ${job.id}: ${error.message}`);
      }
    }
  }

  let statuses = [];
  if (headSha && github.rest.repos?.getCombinedStatusForRef) {
    try {
      const { data } = await github.rest.repos.getCombinedStatusForRef({
        owner, repo, ref: headSha, per_page: 100,
      });
      statuses = (data?.statuses || []).map(status => ({
        context: status.context,
        state: status.state,
        description: status.description || '',
        target_url: status.target_url || '',
      }));
    } catch (error) {
      core.warning(`Failed to query commit statuses for ${headSha}: ${error.message}`);
    }
  }

  let checks = [];
  if (headSha && github.rest.checks?.listForRef) {
    try {
      const checkRuns = await github.paginate(github.rest.checks.listForRef, {
        owner, repo, ref: headSha, filter: 'latest', per_page: 100,
      });
      checks = (checkRuns || [])
        .filter(check => {
          if (!check || gateJobIds.has(check.id)) return false;
          if (selfJobName && check.name === selfJobName && check.status !== 'completed') return false;
          return true;
        })
        .map(check => ({
          name: check.name,
          status: check.status,
          conclusion: check.conclusion,
          html_url: check.html_url,
          title: check.output?.title || '',
          summary: String(check.output?.summary || '')
            .split(/\r?\n/)
            .map(line => line.trim())
            .find(Boolean)
            ?.slice(0, 200) || '',
        }));
    } catch (error) {
      core.warning(`Failed to query check runs for ${headSha}: ${error.message}`);
    }
  }

  let mergeable = {};
  if (prNumber && github.rest.pulls?.get) {
    try {
      const { data } = await github.rest.pulls.get({ owner, repo, pull_number: prNumber });
      mergeable = {
        mergeable: data?.mergeable ?? null,
        mergeable_state: data?.mergeable_state || '',
        base_ref: data?.base?.ref || '',
      };
    } catch (error) {
      core.warning(`Failed to query mergeable state of #${prNumber}: ${error.message}`);
    }
  }

  core.setOutput('statuses', JSON.stringify(statuses));
  core.setOutput('checks', JSON.stringify(checks));
  core.setOutput('mergeable', JSON.stringify(mergeable));
}

async function collectBlockerFacts({
  github, owner, repo, pull, core, apiBudget = BLOCKER_API_CALL_BUDGET,
}) {
  let calls = 0;
  const budget = Math.max(1, Number(apiBudget) || BLOCKER_API_CALL_BUDGET);
  const nextCall = async (label, fn) => {
    if (calls >= budget) {
      core.warning(`Blocker facts skipped ${label}: API budget (${budget}) exhausted.`);
      return null;
    }
    calls += 1;
    try {
      return await fn();
    } catch (error) {
      // These facts only add detail. A failed read must not stop the blocker report.
      core.warning(`Blocker facts could not read ${label}: ${error?.message || error}`);
      return null;
    }
  };

  const facts = { pr_files: null, source_issue: { read: false, reason: 'not read' } };
  if (!pull || !pull.number) {
    facts.source_issue = { read: false, reason: 'no pull request context' };
    return facts;
  }

  // Each page is one API call. Keep two calls for the source issue, and leave the list unread
  // rather than incomplete when it does not fit.
  let files = [];
  for (let page = 1; files; page += 1) {
    if (page > 1 && calls >= budget - 2) {
      core.warning(`Blocker facts left the PR file list unread: more than ${page - 1} pages.`);
      files = null;
      break;
    }
    const response = await nextCall('PR files', () => github.rest.pulls.listFiles({
      owner, repo, pull_number: pull.number, per_page: 100, page,
    }));
    if (!Array.isArray(response?.data)) {
      files = null;
      break;
    }
    files.push(...response.data);
    if (response.data.length < 100) break;
  }
  if (files) {
    facts.pr_files = files
      .map(file => (typeof file?.filename === 'string' ? file.filename : ''))
      .filter(Boolean);
  }

  const issueNumber = extractIssueNumberFromPull(pull);
  if (!issueNumber) {
    facts.source_issue = { read: false, reason: 'no linked source issue on the pull request' };
    return facts;
  }

  const issue = await nextCall('source issue', async () => {
    const { data } = await github.rest.issues.get({
      owner, repo, issue_number: issueNumber,
    });
    return data;
  });
  if (!issue) {
    facts.source_issue = { read: false, reason: `source issue #${issueNumber} could not be read` };
    return facts;
  }

  facts.source_issue = {
    read: true,
    number: issueNumber,
    state: String(issue.state || 'unknown'),
  };
  if (String(issue.state || '').toLowerCase() !== 'closed') {
    return facts;
  }

  // GitHub records what closed an issue. A merged PR that only mentions it is not the closer.
  const closer = await nextCall('source issue closer', () => github.graphql(
    `query ($owner: String!, $repo: String!, $number: Int!) {
      repository(owner: $owner, name: $repo) {
        issue(number: $number) {
          timelineItems(last: 1, itemTypes: [CLOSED_EVENT]) {
            nodes { ... on ClosedEvent { closer {
              ... on PullRequest { number merged repository { nameWithOwner } }
            } } }
          }
        }
      }
    }`,
    { owner, repo, number: issueNumber },
  ).then(data => data?.repository?.issue?.timelineItems?.nodes?.[0]?.closer || null)
    .catch((error) => {
      core.warning(`Could not read what closed issue #${issueNumber}: ${error.message}`);
      return null;
    }));
  const sameRepo = String(closer?.repository?.nameWithOwner || '').toLowerCase()
    === `${owner}/${repo}`.toLowerCase();
  if (closer?.merged && closer.number && sameRepo) {
    facts.source_issue.closed_by_pr = closer.number;
  }
  return facts;
}

// Every identity that this workflow's tokens can publish as: the job token, the two Apps and the PATs.
const BLOCKER_PUBLISHER_LOGINS = new Set([
  'github-actions[bot]', 'agents-workflows-bot[bot]', 'stranske-keepalive[bot]',
  'stranske', 'stranske-automation-bot',
]);

/** True for a blocker comment this workflow published, not one that only quotes the marker. */
function isPublishedGateBlocker(comment) {
  const body = String(comment?.body || '').trimStart();
  const meta = extractAnchoredMetadata(body, GATE_BLOCKER_ANCHOR);
  if (!meta || !body.startsWith(meta.raw)) return false;
  return BLOCKER_PUBLISHER_LOGINS.has(String(comment.user?.login || '').toLowerCase());
}

/** True when the completed run is the Gate workflow itself, not another one named `Gate`. */
function isCanonicalGateRun(workflowRun, workflow) {
  const path = String(workflowRun?.path || workflow?.path || '').split('@')[0];
  return path === GATE_WORKFLOW_PATH;
}

async function verifyGateBlockerApplicability({
  github, owner, repo, pr, sha, workflowRun, core,
}) {
  if (!github?.rest?.pulls?.get) {
    core.warning(`Could not confirm the current PR #${pr} head; skipping gate blocker comment update.`);
    return { applicable: false, pull: null };
  }

  let pull;
  try {
    const { data } = await github.rest.pulls.get({
      owner,
      repo,
      pull_number: pr,
    });
    pull = data || null;
  } catch (error) {
    core.warning(
      `Could not confirm the current PR #${pr} head; skipping gate blocker comment update: ${error.message}`,
    );
    return { applicable: false, pull: null };
  }

  const liveHead = String(pull?.head?.sha || '').trim();
  if (!liveHead || liveHead.toLowerCase() !== sha.toLowerCase()) {
    core.notice('Gate blocker action belongs to a superseded PR head; skipping comment update.');
    core.notice(
      `Gate blocker run head ${sha.slice(0, 12)} does not match live PR #${pr} head ${liveHead ? liveHead.slice(0, 12) : 'unknown'}; skipping gate blocker comment update.`,
    );
    return { applicable: false, pull };
  }

  const runPull = Array.isArray(workflowRun?.pull_requests)
    ? workflowRun.pull_requests.find(ref => Number(ref?.number) === pr)
    : null;
  const runBaseRef = runPull?.base?.ref;
  if (runBaseRef && runBaseRef !== pull?.base?.ref) {
    core.notice(`Gate blocker run base does not match live PR #${pr} base; skipping comment update.`);
    return { applicable: false, pull };
  }

  const runId = Number(workflowRun?.id || 0);
  if (runId > 0) {
    const runAttempt = Number(workflowRun?.run_attempt || 0);
    if (runAttempt > 0 && github.rest.actions?.getWorkflowRun) {
      try {
        const { data: liveRun } = await github.rest.actions.getWorkflowRun({
          owner,
          repo,
          run_id: runId,
        });
        if (liveRun?.run_attempt && Number(liveRun.run_attempt) > runAttempt) {
          core.notice(
            `Gate run ${runId} attempt ${runAttempt} was superseded by attempt ${liveRun.run_attempt}; skipping gate blocker comment update.`,
          );
          return { applicable: false, pull };
        }
      } catch (error) {
        core.warning(
          `Could not verify Gate run ${runId} attempt freshness; skipping gate blocker comment update: ${error.message}`,
        );
        return { applicable: false, pull };
      }
    }

    const workflowId = workflowRun?.workflow_id;
    if (workflowId && github.rest.actions?.listWorkflowRuns) {
      try {
        const response = await github.rest.actions.listWorkflowRuns({
          owner,
          repo,
          workflow_id: workflowId,
          branch: workflowRun.head_branch || pull?.head?.ref || undefined,
          event: 'pull_request',
          per_page: 100,
        });
        const runs = response?.data?.workflow_runs || [];
        const shaLower = sha.toLowerCase();
        const runHeadLower = String(workflowRun.head_sha || '').trim().toLowerCase();
        const hasNewerRun = runs.some(other => {
          if (!other || Number(other.id || 0) <= runId) return false;
          const otherPulls = Array.isArray(other.pull_requests) ? other.pull_requests : [];
          const samePull = otherPulls.find(ref => Number(ref?.number) === pr);
          // Explicit PR associations take precedence over SHA matching.
          if (!samePull && otherPulls.some(ref => Number(ref?.number) > 0)) return false;

          const otherHead = String(other.head_sha || '').trim().toLowerCase();
          if (otherHead && (otherHead === shaLower || (runHeadLower && otherHead === runHeadLower))) {
            return true;
          }
          return String(samePull?.head?.sha || '').trim().toLowerCase() === shaLower;
        });
        if (hasNewerRun) {
          core.notice(
            `Gate run ${runId} for PR #${pr} (${sha.slice(0, 12)}) is superseded by a newer Gate run; skipping gate blocker comment update.`,
          );
          return { applicable: false, pull };
        }
      } catch (error) {
        core.warning(
          `Could not check for newer Gate runs on PR #${pr}; skipping gate blocker comment update: ${error.message}`,
        );
        return { applicable: false, pull };
      }
    }
  }

  return { applicable: true, pull };
}

function clearGateBlockerOutputs(core, reason) {
  core.setOutput('head_sha', '');
  core.setOutput('pr_number', '');
  core.setOutput('runs', '[]');
  core.setOutput('statuses', '[]');
  core.setOutput('checks', '[]');
  core.setOutput('mergeable', '{}');
  core.setOutput('pr_files_json', 'null');
  core.setOutput('source_issue_json', JSON.stringify({ read: false, reason }));
  core.setOutput('gate_state', '');
  core.setOutput('gate_description', '');
}

async function prepareGateBlockerPublish({ github: rawGithub, context, core }) {
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const workflowRun = context.payload.workflow_run || {};
  if (!isCanonicalGateRun(workflowRun, context.payload.workflow)) {
    core.warning(`Run ${workflowRun.id || 'unknown'} is not from ${GATE_WORKFLOW_PATH}; skipping gate blocker facts.`);
    clearGateBlockerOutputs(core, 'not the canonical Gate workflow');
    return;
  }
  const gateConclusion = String(workflowRun.conclusion || '').toLowerCase();
  const tracked = trackedGateContext(context, workflowRun);
  process.env.BLOCKER_MAX_JOB_LOGS = String(MAX_BLOCKER_JOB_LOGS);
  process.env.GATE_JOB_LOGS_DIR = process.env.GATE_JOB_LOGS_DIR || 'gate_job_logs';
  const recordingCore = coreRecordingOutputs(core);
  await discoverWorkflowRuns({ github, context: tracked, core: recordingCore });
  const headSha = String(recordingCore.getOutput('head_sha') || '').trim();
  const prNumber = Number(recordingCore.getOutput('pr_number') || 0);
  if (!headSha || !Number.isSafeInteger(prNumber) || prNumber <= 0) {
    clearGateBlockerOutputs(core, 'stale or unresolved gate run');
    return;
  }

  const { applicable, pull: livePull } = await verifyGateBlockerApplicability({
    github,
    owner: context.repo.owner,
    repo: context.repo.repo,
    pr: prNumber,
    sha: headSha,
    workflowRun,
    core,
  });
  if (!applicable) {
    clearGateBlockerOutputs(core, 'superseded gate run');
    return;
  }

  const collected = JSON.parse(recordingCore.getOutput('runs') || '[]');

  await collectBlockerData({
    github,
    owner: context.repo.owner,
    repo: context.repo.repo,
    headSha,
    prNumber,
    collected,
    core: recordingCore,
    logsDir: process.env.GATE_JOB_LOGS_DIR,
    maxFailedJobLogs: MAX_BLOCKER_JOB_LOGS,
  });
  core.setOutput('runs', JSON.stringify(collected));

  const pull = livePull || workflowRun.pull_requests?.[0] || null;

  const facts = await collectBlockerFacts({
    github,
    owner: context.repo.owner,
    repo: context.repo.repo,
    pull,
    core,
    apiBudget: BLOCKER_API_CALL_BUDGET,
  });

  const gateVerdict = gateConclusion === 'success'
    ? { state: 'success', description: 'Gate workflow succeeded.' }
    : gateConclusion === 'failure'
      ? { state: 'failure', description: 'Gate workflow failed.' }
      : gateConclusion
        ? { state: 'error', description: `Gate workflow concluded with ${gateConclusion}.` }
        : null;

  core.setOutput('pr_files_json', JSON.stringify(facts.pr_files));
  core.setOutput('source_issue_json', JSON.stringify(facts.source_issue));
  if (gateVerdict) {
    core.setOutput('gate_state', gateVerdict.state);
    core.setOutput('gate_description', gateVerdict.description);
  } else {
    core.setOutput('gate_state', '');
    core.setOutput('gate_description', '');
  }
}

async function gateBlockerHeadIsCurrent({ github, owner, repo, pr, headSha, core }) {
  const sha = String(headSha || '').trim();
  if (!sha) {
    return false;
  }
  try {
    const { data: livePr } = await github.rest.pulls.get({ owner, repo, pull_number: pr });
    if (livePr?.head?.sha !== sha) {
      core.notice('Gate blocker action belongs to a superseded PR head; skipping comment update.');
      return false;
    }
    return true;
  } catch (error) {
    core.warning(`Could not confirm the current PR head; skipping gate blocker comment: ${error.message}`);
    return false;
  }
}

async function upsertGateBlockerComment({ github: rawGithub, context, core, prNumber, headSha, body }) {
  const pr = Number(prNumber || 0);
  const sha = String(headSha || '').trim();
  const text = String(body || '').trim();
  if (!Number.isSafeInteger(pr) || pr <= 0 || !sha) {
    core.notice('Missing PR number or head SHA; skipping gate blocker comment update.');
    return;
  }

  const { owner, repo } = context.repo;
  let github = rawGithub;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core.warning(`Failed to wrap GitHub client: ${error.message}`);
  }

  const workflowRun = context.payload?.workflow_run || null;
  const marker = `<!-- gate-blocker: pr=${pr} head=${sha.slice(0, 12)} -->`;
  if (!text || !text.includes('## Why this pull request is not merged')) {
    const comments = await github.paginate(github.rest.issues.listComments, {
      owner,
      repo,
      issue_number: pr,
      per_page: 100,
    });
    const blockerComments = (comments || []).filter(comment => {
      if (!comment?.id || !isPublishedGateBlocker(comment)) return false;
      const meta = extractAnchoredMetadata(comment?.body, GATE_BLOCKER_ANCHOR);
      if (!meta) return false;
      if (meta.pr && Number(meta.pr) !== pr) return false;
      return true;
    });
    if (!blockerComments.length) {
      return;
    }

    const { applicable } = await verifyGateBlockerApplicability({
      github,
      owner,
      repo,
      pr,
      sha,
      workflowRun,
      core,
    });
    if (!applicable) {
      return;
    }

    for (const existing of blockerComments) {
      await github.rest.issues.deleteComment({
        owner,
        repo,
        comment_id: existing.id,
      });
    }
    core.notice('Removed gate blocker comment because nothing blocks the merge.');
    return;
  }

  const { applicable } = await verifyGateBlockerApplicability({
    github,
    owner,
    repo,
    pr,
    sha,
    workflowRun,
    core,
  });
  if (!applicable) {
    return;
  }

  const upsertContext = Object.assign(Object.create(Object.getPrototypeOf(context)), context);
  upsertContext.payload = { ...(context.payload || {}), pull_request: { number: pr, head: { sha } } };
  await upsertAnchoredComment({
    github: rawGithub,
    context: upsertContext,
    core,
    prNumber: pr,
    body: `${marker}\n${text}\n`,
    anchorPattern: GATE_BLOCKER_ANCHOR,
    fallbackMarker: `${GATE_BLOCKER_FALLBACK} pr=${pr} `,
    isOwnComment: isPublishedGateBlocker,
  });
}

async function discoverWorkflowRuns({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }
  const { owner, repo } = context.repo;
  const workflowRun = context.payload.workflow_run || {};
  const prFromPayload = Array.isArray(workflowRun.pull_requests)
    ? workflowRun.pull_requests.find(item => item && item.head && item.head.sha)
    : null;
  const recoveringGate = context.eventName === 'workflow_run';
  const dispatchedGate = context.eventName === 'workflow_dispatch';
  const dispatchInput = context.payload.inputs?.pr_number;
  const dispatchPr = Number(dispatchInput);
  const boundDispatch = dispatchedGate && Number.isSafeInteger(dispatchPr) &&
    dispatchPr > 0 && String(dispatchPr) === dispatchInput;
  const inlineHead = (context.eventName === 'pull_request' || boundDispatch)
    ? context.payload.pull_request?.head?.sha || (boundDispatch ? context.sha : '') : '';
  const headSha = recoveringGate
    ? await resolveRecoveryHead(github, context.repo, workflowRun, prFromPayload, core)
    : (inlineHead || context.sha || '').trim();
  if (recoveringGate && !headSha) {
    core.notice('Skipping Maint 46 recovery: originating Gate does not match the associated PR head.');
    core.setOutput('runs', '[]');
    core.setOutput('ci_run_id', '');
    core.setOutput('gate_run_id', '');
    core.setOutput('head_sha', '');
    return;
  }

  const parseJsonInput = (raw, fallback) => {
    if (!raw) {
      return fallback;
    }
    try {
      return JSON.parse(raw);
    } catch (error) {
      core.warning(`Failed to parse JSON input: ${error}`);
      return fallback;
    }
  };

  const defaultWorkflowTargets = [
    { key: 'gate', display_name: 'Gate', workflow_path: '.github/workflows/pr-00-gate.yml' },
  ];

  const workflowTargetsRaw = process.env.WORKFLOW_TARGETS_JSON;
  const workflowTargetsInput = parseJsonInput(workflowTargetsRaw, defaultWorkflowTargets);
  const workflowTargetsSource = Array.isArray(workflowTargetsInput) ? workflowTargetsInput : defaultWorkflowTargets;

  function normalizeTargetProps(target) {
    return {
      key: target.key,
      displayName: target.display_name || target.displayName || target.key || 'workflow',
      workflowPath: target.workflow_path || target.workflowPath || '',
      workflowFile: target.workflow_file || target.workflowFile || target.workflow_id || target.workflowId || '',
      workflowName: target.workflow_name || target.workflowName || '',
      workflowIds: Array.isArray(target.workflow_ids)
        ? target.workflow_ids
        : (target.workflowIds && Array.isArray(target.workflowIds) ? target.workflowIds : []),
    };
  }

  const workflowTargets = workflowTargetsSource
    .map(normalizeTargetProps)
    .filter(target => target && target.key);

  const normalizePath = (value) => {
    if (!value) return '';
    return String(value).replace(/^\.\//, '').replace(/^\/+/, '');
  };

  async function loadWorkflowRun(identifier) {
    if (!identifier) {
      return null;
    }
    try {
      const response = await github.rest.actions.listWorkflowRuns({
        owner,
        repo,
        workflow_id: identifier,
        head_sha: headSha || undefined,
        event: 'pull_request',
        per_page: 10,
      });
      const runs = response.data.workflow_runs || [];
      if (!runs.length) {
        return null;
      }
      if (!headSha) {
        return runs[0];
      }
      const exact = runs.find(item => item.head_sha === headSha);
      return exact || runs[0];
    } catch (error) {
      core.warning(`Failed to query workflow runs for "${identifier}": ${error}`);
      return null;
    }
  }

  async function loadInlineGate() {
    if (dispatchedGate && context.sha !== headSha) {
      core.warning('Gate dispatch ref does not match the resolved PR head.');
      return null;
    }
    const runId = context.runId;
    const attempt = Number(process.env.GITHUB_RUN_ATTEMPT || 1);
    try {
      const { data: run } = await github.rest.actions.getWorkflowRunAttempt({
        owner,
        repo,
        run_id: runId,
        attempt_number: attempt,
      });
      if (run?.id === runId && run.run_attempt === attempt &&
          (run.head_sha === headSha || run.head_sha === context.sha)) {
        return run;
      }
      core.warning('Gate attempt identity does not match the current workflow.');
    } catch (error) {
      core.warning(`Failed to query the current Gate attempt: ${error.message}`);
    }
    return null;
  }

  async function loadJobs(runId, runAttempt) {
    if (!runId) {
      return [];
    }
    try {
      const args = { owner, repo, run_id: runId, per_page: 100 };
      const jobs = runAttempt
        ? await github.paginate(github.rest.actions.listJobsForWorkflowRunAttempt, {
          ...args, attempt_number: runAttempt,
        })
        : await github.paginate(github.rest.actions.listJobsForWorkflowRun, args);
      return jobs
        .filter(job => job)
        .map(job => ({
          id: job.id,
          name: job.name,
          conclusion: job.conclusion,
          status: job.status,
          html_url: job.html_url,
        }));
    } catch (error) {
      core.warning(`Failed to query jobs for workflow run ${runId}: ${error}`);
      return [];
    }
  }

  async function resolveRun(target) {
    const candidates = [];
    if (Array.isArray(target.workflowIds) && target.workflowIds.length) {
      for (const id of target.workflowIds) {
        if (id) {
          candidates.push(id);
        }
      }
    }
    if (target.workflowPath) {
      candidates.push(normalizePath(target.workflowPath));
    }
    if (target.workflowFile) {
      candidates.push(normalizePath(target.workflowFile));
    }
    if (target.workflowName) {
      candidates.push(target.workflowName);
    }
    if (!candidates.length) {
      candidates.push(target.key);
    }

    for (const identifier of candidates) {
      const run = await loadWorkflowRun(identifier);
      if (run) {
        return run;
      }
    }
    return null;
  }

  const collected = [];
  const droppedJobIds = new Set();
  const selfJob = (process.env.GATE_SELF_JOB_NAME || '').trim();
  let excludedSelfJobName = '';
  for (const target of workflowTargets) {
    const originatingGate = recoveringGate && target.key === 'gate';
    const currentGate = inlineHead && target.key === 'gate';
    let run;
    if (originatingGate) {
      run = workflowRun;
    } else if (currentGate) {
      run = await loadInlineGate();
    } else {
      run = await resolveRun(target);
    }
    if (run) {
      let jobs = await loadJobs(run.id, originatingGate || currentGate ? run.run_attempt : undefined);
      // The job rendering this summary is still running; reporting it would
      // leave a permanent "in progress" row in the published comment.
      if (currentGate && selfJob) {
        excludedSelfJobName = selfJob;
        jobs = jobs.filter(job => {
          const isRunningSelf = job.name === selfJob && job.status !== 'completed';
          if (isRunningSelf && job.id) droppedJobIds.add(job.id);
          return !isRunningSelf;
        });
      }
      collected.push({
        key: target.key,
        displayName: target.displayName,
        present: true,
        id: run.id,
        run_attempt: run.run_attempt,
        conclusion: run.conclusion,
        status: run.status,
        html_url: run.html_url,
        jobs,
      });
    } else {
      collected.push({
        key: target.key,
        displayName: target.displayName,
        present: false,
        jobs: [],
      });
    }
  }

  const gateRun = collected.find(entry => entry.key === 'gate' && entry.present);
  const gateRunId = gateRun ? String(gateRun.id) : '';
  const prNumber = Number(
    context.payload.pull_request?.number || prFromPayload?.number || (boundDispatch ? dispatchPr : 0),
  );
  const validPr = Number.isSafeInteger(prNumber) && prNumber > 0 ? prNumber : 0;

  core.setOutput('pr_number', validPr ? String(validPr) : '');
  core.setOutput('runs', JSON.stringify(collected));
  core.setOutput('ci_run_id', gateRunId);
  core.setOutput('gate_run_id', gateRunId);
  core.setOutput('head_sha', headSha || '');
  core.notice(`Collected ${collected.filter(entry => entry.present).length} Gate workflow runs for head ${headSha}`);
}

async function propagateGateCommitStatus({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const { owner, repo } = context.repo;
  const sha = process.env.HEAD_SHA || '';
  if (!sha) {
    core.info('Head SHA missing; skipping Gate commit status update.');
    return;
  }

  const conclusion = (process.env.RUN_CONCLUSION || '').toLowerCase();
  const status = (process.env.RUN_STATUS || '').toLowerCase();
  let state = 'pending';
  let description = 'Gate workflow status pending.';

  if (conclusion === 'success') {
    state = 'success';
    description = 'Gate workflow succeeded.';
  } else if (conclusion === 'failure') {
    state = 'failure';
    description = 'Gate workflow failed.';
  } else if (conclusion === 'cancelled') {
    state = 'error';
    description = 'Gate workflow was cancelled.';
  } else if (conclusion === 'timed_out') {
    state = 'error';
    description = 'Gate workflow timed out.';
  } else if (conclusion === 'action_required') {
    state = 'pending';
    description = 'Gate workflow requires attention.';
  } else if (!conclusion) {
    if (status === 'completed') {
      description = 'Gate workflow completed with unknown result.';
    } else if (status === 'in_progress') {
      description = 'Gate workflow is still running.';
    } else if (status === 'queued') {
      description = 'Gate workflow is queued.';
    }
  } else {
    description = `Gate workflow concluded with ${conclusion}.`;
  }

  const MAX_DESCRIPTION_LENGTH = 140;
  const trimmed = description.length > MAX_DESCRIPTION_LENGTH
    ? `${description.slice(0, MAX_DESCRIPTION_LENGTH - 3)}...`
    : description;
  const runId = context.payload?.workflow_run?.id || context.runId;
  const baseUrl = process.env.GITHUB_SERVER_URL || 'https://github.com';
  const targetUrl = process.env.GATE_RUN_URL || `${baseUrl.replace(/\/$/, '')}/${owner}/${repo}/actions/runs/${runId}`;

  try {
    await github.rest.repos.createCommitStatus({
      owner,
      repo,
      sha,
      state,
      context: 'Gate / gate',
      description: trimmed,
      target_url: targetUrl,
    });
    core.info(`Propagated Gate commit status (${state}) for ${sha}.`);
  } catch (error) {
    core.warning(`Failed to propagate Gate commit status: ${error.message}`);
  }
}

async function resolveAutofixContext({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const run = context.payload.workflow_run;
  const owner = context.repo.owner;
  const repo = context.repo.repo;
  const prefix = process.env.COMMIT_PREFIX || 'chore(autofix):';
  const payloadPr = run && Array.isArray(run.pull_requests)
    ? run.pull_requests.find(item => item && typeof item.number === 'number')
    : null;
  const branch = (payloadPr?.head?.ref || run?.head_branch || '').trim();
  const headSha = (payloadPr?.head?.sha || run?.head_sha || '').trim();

  const result = {
    found: 'false',
    pr: '',
    head_ref: branch || '',
    head_sha: headSha || '',
    same_repo: 'false',
    loop_skip: 'false',
    small_eligible: 'false',
    file_count: '0',
    change_count: '0',
    safe_paths: '',
    unsafe_paths: '',
    safe_file_count: '0',
    unsafe_file_count: '0',
    safe_change_count: '0',
    unsafe_change_count: '0',
    all_safe: 'false',
    has_opt_in: 'false',
    has_patch_label: 'false',
    is_draft: run.event === 'pull_request' && run.head_repository ? (run.pull_requests?.[0]?.draft ? 'true' : 'false') : 'false',
    run_conclusion: run.conclusion || '',
    actor: (run.triggering_actor?.login || run.actor?.login || '').toLowerCase(),
    head_subject: '',
    failure_tracker_skip: 'false',
  };

  if (!branch || !headSha) {
    core.info('Workflow run missing branch or head SHA; skipping.');
    for (const [key, value] of Object.entries(result)) {
      core.setOutput(key, value);
    }
    return;
  }

  const headShaLower = (headSha || '').toLowerCase();
  let pr = null;
  let prNumber = null;

  if (payloadPr) {
    prNumber = Number(payloadPr.number);
    if (!Number.isNaN(prNumber)) {
      try {
        const prResponse = await github.rest.pulls.get({ owner, repo, pull_number: prNumber });
        pr = prResponse.data;
      } catch (error) {
        core.warning(`Failed to load PR #${prNumber} from workflow payload: ${error.message}`);
      }
    }
  }

  let openPrs = [];
  if (!pr) {
    openPrs = await github.paginate(github.rest.pulls.list, {
      owner,
      repo,
      state: 'open',
      per_page: 100,
    });

    if (headShaLower) {
      pr = openPrs.find(item => (item.head?.sha || '').toLowerCase() === headShaLower) || null;
    }

    if (!pr && branch) {
      const branchLower = branch.toLowerCase();
      pr = openPrs.find(item => (item.head?.ref || '').toLowerCase() === branchLower) || null;
    }

    if (!pr && openPrs.length) {
      pr = openPrs[0];
    }
  }

  if (!pr) {
    core.info(`Unable to locate an open PR for workflow run (head_sha=${headSha}, branch=${branch || 'n/a'})`);
    for (const [key, value] of Object.entries(result)) {
      core.setOutput(key, value);
    }
    return;
  }

  prNumber = Number(pr.number);
  result.found = 'true';
  result.pr = String(prNumber);
  result.head_ref = pr.head?.ref || branch;
  result.head_sha = pr.head?.sha || headSha;
  result.same_repo = pr.head?.repo?.full_name === `${owner}/${repo}` ? 'true' : 'false';
  result.is_draft = pr.draft ? 'true' : 'false';

  const resolvedHeadRef = result.head_ref || branch || 'unknown-ref';
  const resolvedHeadSha = result.head_sha || headSha || 'unknown-sha';
  const gateRunId = run?.id ? String(run.id) : 'unknown-run';
  core.notice(
    `Resolved PR #${result.pr} (${resolvedHeadRef} @ ${resolvedHeadSha}) for Gate run ${gateRunId}.`,
  );

  const failureTrackerSkipPrs = new Set([10, 12]);
  if (failureTrackerSkipPrs.has(prNumber)) {
    core.info(`PR #${prNumber} flagged to skip failure tracker updates (legacy duplicate).`);
    result.failure_tracker_skip = 'true';
  }

  const labels = Array.isArray(pr.labels)
    ? pr.labels
        .filter(label => label && typeof label.name === 'string')
        .map(label => label.name)
    : [];
  const optLabel = process.env.AUTOFIX_LABEL || 'autofix:clean';
  const patchLabel = process.env.AUTOFIX_PATCH_LABEL || 'autofix:patch';
  result.has_opt_in = labels.includes(optLabel) ? 'true' : 'false';
  result.has_patch_label = labels.includes(patchLabel) ? 'true' : 'false';
  try {
    result.labels_json = JSON.stringify(labels);
  } catch (error) {
    core.warning(`Failed to serialise label list: ${error}`);
    result.labels_json = '[]';
  }
  result.title = pr.title || '';

  try {
    const commit = await github.rest.repos.getCommit({ owner, repo, ref: result.head_sha });
    const subject = (commit.data.commit.message || '').split('\n')[0];
    result.head_subject = subject;
    const actor = result.actor;
    const isAutomation = actor === 'github-actions' || actor === 'github-actions[bot]';
    const subjectLower = subject.toLowerCase();
    const prefixLower = prefix.toLowerCase();
    if (isAutomation && prefixLower && subjectLower.startsWith(prefixLower)) {
      core.info(`Loop guard engaged for actor ${actor}: detected prior autofix commit.`);
      result.loop_skip = 'true';
    }
  } catch (error) {
    core.warning(`Unable to inspect commit message for loop guard: ${error.message}`);
  }

  if (result.found === 'true') {
    const files = await github.paginate(github.rest.pulls.listFiles, {
      owner,
      repo,
      pull_number: pr.number,
      per_page: 100,
    });
    const safeSuffixes = ['.py', '.pyi', '.toml', '.cfg', '.ini'];
    const safeBasenames = new Set([
      'pyproject.toml',
      'ruff.toml',
      '.ruff.toml',
      'mypy.ini',
      '.pre-commit-config.yaml',
      'pytest.ini',
      '.coveragerc',
    ].map(name => name.toLowerCase()));
    const isSafePath = (filepath) => {
      const lower = filepath.toLowerCase();
      if (safeSuffixes.some(suffix => lower.endsWith(suffix))) {
        return true;
      }
      for (const name of safeBasenames) {
        if (lower === name || lower.endsWith(`/${name}`)) {
          return true;
        }
      }
      return false;
    };
    const totalFiles = files.length;
    const totalChanges = files.reduce((acc, file) => acc + (file.changes || 0), 0);
    const safeFiles = files.filter(file => isSafePath(file.filename));
    const unsafeFiles = files.filter(file => !isSafePath(file.filename));
    const safeChanges = safeFiles.reduce((acc, file) => acc + (file.changes || 0), 0);
    const unsafeChanges = totalChanges - safeChanges;
    const allSafe = unsafeFiles.length === 0;
    const limitFiles = Number(process.env.AUTOFIX_MAX_FILES || 40);
    const limitChanges = Number(process.env.AUTOFIX_MAX_CHANGES || 800);
    const baseEligible = labels.includes(optLabel);
    const safeEligible = baseEligible && safeFiles.length > 0 && safeFiles.length <= limitFiles && safeChanges <= limitChanges;
    result.small_eligible = safeEligible ? 'true' : 'false';
    result.file_count = String(totalFiles);
    result.change_count = String(totalChanges);
    result.safe_paths = safeFiles.map(file => file.filename).join('\n');
    result.unsafe_paths = unsafeFiles.map(file => file.filename).join('\n');
    result.safe_file_count = String(safeFiles.length);
    result.unsafe_file_count = String(unsafeFiles.length);
    result.safe_change_count = String(safeChanges);
    result.unsafe_change_count = String(unsafeChanges);
    result.all_safe = allSafe ? 'true' : 'false';
  }

  for (const [key, value] of Object.entries(result)) {
    core.setOutput(key, value ?? '');
  }
}

async function inspectFailingJobs({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const run = context.payload.workflow_run;
  const owner = context.repo.owner;
  const repo = context.repo.repo;
  const conclusion = (run.conclusion || '').toLowerCase();

  const setOutputs = ({
    trivial = 'false',
    names = '',
    count = '0',
    incomplete = 'false',
    hasJobs = 'false',
  } = {}) => {
    core.setOutput('trivial', trivial);
    core.setOutput('names', names);
    core.setOutput('count', count);
    core.setOutput('incomplete', incomplete);
    core.setOutput('has_jobs', hasJobs);
  };

  if (!run.id) {
    setOutputs({ incomplete: 'true' });
    return;
  }

  if (conclusion === 'success') {
    setOutputs();
    return;
  }

  if (conclusion && conclusion !== 'failure') {
    setOutputs({ incomplete: 'true' });
    return;
  }

  const keywords = (process.env.AUTOFIX_TRIVIAL_KEYWORDS || 'lint,format,style,doc,ruff,mypy,type,black,isort,label,test').split(',')
    .map(str => str.trim().toLowerCase())
    .filter(Boolean);

  const jobs = await github.paginate(github.rest.actions.listJobsForWorkflowRun, {
    owner,
    repo,
    run_id: run.id,
    per_page: 100,
  });

  const failing = jobs.filter(job => {
    const c = (job.conclusion || '').toLowerCase();
    return c && c !== 'success' && c !== 'skipped';
  });

  if (!failing.length) {
    setOutputs();
    return;
  }

  const actionableConclusions = new Set(['failure']);
  const incomplete = failing.some(job => !actionableConclusions.has((job.conclusion || '').toLowerCase()));
  const allTrivial = failing.every(job => {
    const name = (job.name || '').toLowerCase();
    return keywords.some(keyword => name.includes(keyword));
  });

  setOutputs({
    trivial: allTrivial ? 'true' : 'false',
    names: failing.map(job => job.name).join(', '),
    count: String(failing.length),
    incomplete: incomplete ? 'true' : 'false',
    hasJobs: 'true',
  });
}

async function evaluateAutofixRerunGuard({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const prNumber = Number(process.env.PR_NUMBER || '0');
  const headSha = (process.env.HEAD_SHA || '').toLowerCase();
  const sameRepo = (process.env.SAME_REPO || '').toLowerCase() === 'true';
  const hasPatchLabel = (process.env.HAS_PATCH_LABEL || '').toLowerCase() === 'true';
  const markerPrefix = '<!-- autofix-meta:';

  const setOutputs = (skip, reason = '') => {
    core.setOutput('skip', skip ? 'true' : 'false');
    core.setOutput('reason', reason);
  };

  if (!prNumber || !headSha) {
    setOutputs(false);
    return;
  }

  if (sameRepo || !hasPatchLabel) {
    setOutputs(false);
    return;
  }

  const comments = await github.paginate(github.rest.issues.listComments, {
    owner: context.repo.owner,
    repo: context.repo.repo,
    issue_number: prNumber,
    per_page: 100,
  });

  for (const comment of comments) {
    const body = comment.body || '';
    if (!body.includes(markerPrefix)) {
      continue;
    }
    const match = body.match(/<!--\s*autofix-meta:[^>]*head=([0-9a-f]+)/i);
    if (!match) {
      continue;
    }
    const storedHead = (match[1] || '').toLowerCase();
    if (storedHead && storedHead === headSha) {
      core.info(`Autofix patch already generated for commit ${headSha}; skipping rerun.`);
      setOutputs(true, 'duplicate-patch');
      return;
    }
  }

  setOutputs(false);
}

async function resolveGateTrackingContext({ github, context, core }) {
  const payload = context.payload.workflow_run;
  const repositoryId = context.payload.repository?.id;
  if (!payload || payload.event !== 'pull_request' || !repositoryId
    || payload.repository?.id !== repositoryId || payload.head_repository?.id !== repositoryId) {
    core.info('Gate tracker requires a same-repository pull_request run.');
    return null;
  }
  const { owner, repo } = context.repo;
  const { data: run } = await github.rest.actions.getWorkflowRun({ owner, repo, run_id: payload.id });
  if (run.id !== payload.id || run.run_attempt !== payload.run_attempt || run.status !== 'completed'
    || run.head_sha !== payload.head_sha || run.event !== 'pull_request'
    || run.path !== '.github/workflows/pr-00-gate.yml'
    || run.repository?.id !== repositoryId || run.head_repository?.id !== repositoryId) return null;
  const refs = run.pull_requests || [];
  if (refs.length !== 1 || !refs[0].head?.sha) return null;
  const { data: pr } = await github.rest.pulls.get({ owner, repo, pull_number: refs[0].number });
  if (pr.head?.repo?.id !== repositoryId || pr.head?.sha !== refs[0].head.sha) return null;
  const runs = await github.paginate(github.rest.actions.listWorkflowRuns, {
    owner, repo, workflow_id: run.workflow_id, branch: run.head_branch || undefined, event: 'pull_request', per_page: 100,
  });
  const samePrHead = other => (other.pull_requests || []).some(ref =>
    ref.number === refs[0].number && ref.head?.sha === refs[0].head.sha);
  const newer = runs.some(other => other.id > run.id
    && (other.head_sha === run.head_sha || samePrHead(other)));
  if (!runs.some(other => other.id === run.id && other.run_attempt === run.run_attempt) || newer) return null;
  const jobs = await github.paginate(github.rest.actions.listJobsForWorkflowRunAttempt, {
    owner, repo, run_id: run.id, attempt_number: run.run_attempt, per_page: 100,
  });
  if (!jobs.length || jobs.some(job => job.status !== 'completed')) return null;
  const failed = jobs.some(job => ['failure', 'timed_out', 'action_required', 'startup_failure'].includes(job.conclusion));
  const healthy = !failed && run.conclusion === 'success'
    && jobs.every(job => ['success', 'skipped', 'neutral'].includes(job.conclusion));
  return { run, jobs, prNumber: pr.number, failed, healthy };
}

async function updateFailureTracker({ github: rawGithub, context, core, jobs: suppliedJobs }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const run = context.payload.workflow_run;
  const { owner, repo } = context.repo;
  const runId = run.id;
  const prNumberParsed = parseInt(process.env.PR_NUMBER || '', 10);
  const prNumber = Number.isFinite(prNumberParsed) && prNumberParsed > 0 ? prNumberParsed : null;
  const prTag = prNumber ? `<!-- tracked-pr: ${prNumber} -->` : null;
  const prLine = prNumber ? `Tracked PR: #${prNumber}` : null;

  const slugify = (value) => {
    if (!value) {
      return 'unknown-workflow';
    }
    const slug = String(value)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .replace(/--+/g, '-')
      .trim();
    return slug ? slug.slice(0, 80) : 'unknown-workflow';
  };

  const RATE_LIMIT_MINUTES = parseInt(process.env.RATE_LIMIT_MINUTES || '15', 10);
  const STACK_TOKENS_ENABLED = /^true$/i.test(process.env.STACK_TOKENS_ENABLED || 'true');
  const STACK_TOKEN_MAX_LEN = parseInt(process.env.STACK_TOKEN_MAX_LEN || '160', 10);
  const HEAL_THRESHOLD_DESC = `Auto-heal after ${process.env.AUTO_HEAL_INACTIVITY_HOURS || '24'}h stability (success path)`;

  if (/^true$/i.test(process.env.DISABLE_FAILURE_ISSUES || 'false')) return;
  const jobs = suppliedJobs || (await github.rest.actions.listJobsForWorkflowRun({ owner, repo, run_id: runId, per_page: 100 })).data.jobs;
  const failedJobs = jobs.filter(j => ['failure', 'timed_out', 'action_required', 'startup_failure'].includes((j.conclusion || '').toLowerCase()));
  if (!failedJobs.length) {
    core.info('No failed jobs found despite run-level failure — aborting.');
    return;
  }

  let stackTokenNote = 'Stack tokens disabled';
  let stackToken = null;
  if (STACK_TOKENS_ENABLED) {
    const zlib = require('zlib');
    const STACK_TOKEN_RAW = /^true$/i.test(process.env.STACK_TOKEN_RAW || 'false');
    const timestampPrefix = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s*/;
    function normalizeToken(raw, maxLen) {
      if (STACK_TOKEN_RAW) return (raw || 'no-stack').slice(0, maxLen);
      if (!raw) return 'no-stack';
      let t = raw;
      t = t.replace(timestampPrefix, '');
      t = t.replace(/\s+\[[0-9]{1,3}%\]\s*/g, ' ');
      t = t.replace(/\s+/g, ' ').trim();
      const m = t.match(/^[^:]+: [^:]+/);
      if (m) t = m[0];
      if (!t) t = 'no-stack';
      return t.slice(0, maxLen);
    }
    async function extractStackToken(job) {
      try {
        const logs = await github.rest.actions.downloadJobLogsForWorkflowRun({ owner, repo, job_id: job.id });
        const buffer = Buffer.from(logs.data);
        const text = job.name.includes('test')
          ? zlib.gunzipSync(buffer).toString('utf8')
          : buffer.toString('utf8');
        const lines = text.split(/\r?\n/);
        let runnerError = null;
        for (const line of lines) {
          const content = line.replace(timestampPrefix, '');
          // The runner echoes step scripts and PR metadata, which can quote an error or traceback.
          if (content.startsWith('\u001b[36;1m') || content.trimStart().startsWith('GATE_PR_JSON:')) continue;
          if (line.includes('Traceback') || line.includes('Error:')) {
            return normalizeToken(line, STACK_TOKEN_MAX_LEN);
          }
          if (!runnerError && content.startsWith('##[error]') && !content.startsWith('##[error]Process completed')) {
            runnerError = content.slice('##[error]'.length);
          }
        }
        if (runnerError) return normalizeToken(runnerError, STACK_TOKEN_MAX_LEN);
      } catch (error) {
        core.info(`Failed to extract stack token for job ${job.id}: ${error.message}`);
      }
      return null;
    }

    for (const job of failedJobs) {
      stackToken = await extractStackToken(job);
      if (stackToken) {
        break;
      }
    }

    if (stackToken) {
      stackTokenNote = `Stack token: ${stackToken}`;
    } else {
      stackTokenNote = 'Stack token unavailable';
    }
  }

  const signatureParts = failedJobs.map(job => `${job.name} (${job.conclusion || job.status || 'unknown'})`);
  const title = `${slugify(run.name || run.display_title || 'Gate')} failure: ${signatureParts.join(', ')}`;
  const labels = ['ci-failure'];
  const cooldownHours = Number(process.env.NEW_ISSUE_COOLDOWN_HOURS || '12');
  const params = { owner, repo, state: 'open', labels: 'ci-failure', per_page: 100 };
  const openIssues = github.paginate
    ? await github.paginate(github.rest.issues.listForRepo, params)
    : (await github.rest.issues.listForRepo(params)).data;
  const now = Date.now();
  const nowIso = new Date(now).toISOString();
  const runMarker = `<!-- tracked-run: ${runId}:${run.run_attempt || 1} -->`;
  const signatureIssue = openIssues.find(item => !item.pull_request && item.title === title);
  const scope = process.env.COOLDOWN_SCOPE || 'global';
  const recentIssues = openIssues.filter(item => {
    if (item.pull_request) return false;
    if (scope === 'signature' && item.title !== title) return false;
    if (scope === 'workflow' && !item.title.startsWith(`${slugify(run.name || 'Gate')} failure:`)) return false;
    const lastSeen = (item.body || '').match(/^Last seen: (.+)$/m);
    const timestamp = lastSeen ? Date.parse(lastSeen[1]) : NaN;
    return timestamp <= now && now - timestamp < cooldownHours * 3_600_000;
  }).sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  const existing = signatureIssue || recentIssues[0];
  if (existing && (existing.body || '').includes(runMarker)) {
    core.info(`Run ${runId} already tracked; leaving occurrence count unchanged.`);
    return;
  }
  const oldBody = existing?.body || '';
  const occurrences = existing ? Number((oldBody.match(/^Occurrences: (\d+)/m) || [])[1] || 0) + 1 : 1;
  const tags = new Set(oldBody.match(/<!-- tracked-pr: \d+ -->/g) || []);
  if (prTag) tags.add(prTag);
  const lastComment = (oldBody.match(/^Last comment: (.+)$/m) || [])[1];
  const shouldComment = existing && (!lastComment || now - Date.parse(lastComment) >= RATE_LIMIT_MINUTES * 60_000);
  const managedBody = [
    '<!-- ci-failure-managed:start -->',
    `Occurrences: ${occurrences}`,
    `Last seen: ${nowIso}`,
    `Last comment: ${shouldComment ? nowIso : (lastComment || '')}`,
    `Healing threshold: ${HEAL_THRESHOLD_DESC}`,
    runMarker,
    ...tags,
    '',
    '## Failure summary',
    `Workflow: ${run.name || 'Gate'}`,
    `Run ID: ${runId} (attempt ${run.run_attempt || 1})`,
    `Head: ${run.head_sha || ''}`,
    `Run URL: ${run.html_url || ''}`,
    ...(prLine ? [prLine] : []),
    ...failedJobs.map(job => `- ${job.name} (${job.conclusion})`),
    '',
    stackTokenNote,
    '<!-- ci-failure-managed:end -->',
    '',
  ].join('\n');
  const managedRegion = /<!-- ci-failure-managed:start -->[\s\S]*?<!-- ci-failure-managed:end -->\n?/;
  const body = managedRegion.test(oldBody)
    ? oldBody.replace(managedRegion, () => managedBody)
    : managedBody + (oldBody ? `\n${oldBody}` : '');
  if (existing) {
    await github.rest.issues.update({ owner, repo, issue_number: existing.number, body });
    if (shouldComment) {
      await github.rest.issues.createComment({ owner, repo, issue_number: existing.number,
        body: `Recurrence ${occurrences}: ${title}\n${run.html_url || `Run ${runId}`}\n${runMarker}` });
    }
    core.info(`Updated failure issue #${existing.number} (${occurrences} occurrences).`);
  } else {
    const created = await github.rest.issues.create({ owner, repo, title, body, labels });
    core.info(`Created new failure issue #${created.data.number}`);
  }

}

// Gate recovery can clear an alert. Closing a source issue while its repair PR
// is open removes the PR from closer discovery, before the repair reaches main.
async function canAutoCloseFailureIssue(github, { owner, repo, issue_number }, core) {
  try {
    const result = await github.graphql(
      `query($owner: String!, $repo: String!, $number: Int!) {
        repository(owner: $owner, name: $repo) {
          issue(number: $number) {
            closedByPullRequestsReferences(first: 20, includeClosedPrs: false) {
              nodes { state repository { nameWithOwner } }
              pageInfo { hasNextPage }
            }
          }
        }
      }`,
      { owner, repo, number: issue_number },
    );
    const links = result.repository.issue.closedByPullRequestsReferences;
    if (!Array.isArray(links.nodes) || links.pageInfo?.hasNextPage !== false
      || links.nodes.some(pr => !pr?.repository?.nameWithOwner
        || !['OPEN', 'CLOSED', 'MERGED'].includes(pr.state))) {
      throw new Error('incomplete closing PR inventory');
    }
    if (links.nodes.some(pr => pr.state === 'OPEN'
      && pr.repository.nameWithOwner.toLowerCase() !== 'stranske/collab-admin')) {
      core.info(`Keeping issue #${issue_number} open for its linked repair PR.`);
      return false;
    }
    return true;
  } catch {
    core.warning(`Keeping issue #${issue_number} open because closing PRs could not be verified.`);
    return false;
  }
}

async function resolveFailureIssuesForRecoveredPR({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const pr = parseInt(process.env.PR_NUMBER || '', 10);
  if (!Number.isFinite(pr) || pr <= 0) {
    core.info('No PR number detected; skipping failure issue resolution.');
    return;
  }
  const { owner, repo } = context.repo;
  const tag = `<!-- tracked-pr: ${pr} -->`;
  const query = `repo:${owner}/${repo} is:issue is:open label:ci-failure "${tag}"`;
  const items = github.paginate
    ? await github.paginate(github.rest.search.issuesAndPullRequests, { q: query, per_page: 100 })
    : (await github.rest.search.issuesAndPullRequests({ q: query, per_page: 100 })).data.items;
  if (!items.length) {
    core.info(`No open failure issues tagged for PR #${pr}.`);
    return;
  }
  const runUrl = process.env.RUN_URL || (context.payload.workflow_run && context.payload.workflow_run.html_url) || '';
  const nowIso = new Date().toISOString();
  for (const item of items) {
    const issue_number = item.number;
    const { data: issue } = await github.rest.issues.get({ owner, repo, issue_number });
    const currentBody = issue.body || '';
    // Search can still report an issue after recovery removes its tag.
    if (issue.state !== 'open' || !currentBody.includes(tag)) continue;

    let body = currentBody.replaceAll(tag, '');
    const tracksOtherPRs = /<!-- tracked-pr: \d+ -->/.test(body);
    if (tracksOtherPRs || !await canAutoCloseFailureIssue(github, { owner, repo, issue_number }, core)) {
      await github.rest.issues.update({ owner, repo, issue_number, body });
      if (tracksOtherPRs) core.info(`PR #${pr} recovered; issue #${issue_number} still tracks other PRs.`);
      continue;
    }
    body = body
      .replace(/^Resolved:.*$/gim, '')
      .replace(/\n{3,}/g, '\n\n')
      .replace(/^\n+/, '')
      .replace(/\s+$/, '');
    body = `Resolved: ${nowIso}\n${body}`.replace(/\n{3,}/g, '\n\n').replace(/\s+$/, '');
    if (body) {
      body = `${body}\n`;
    }

    const commentLines = [
      `Resolution: Gate run succeeded for PR #${pr}.`,
      runUrl ? `Success run: ${runUrl}` : null,
      `Timestamp: ${nowIso}`,
    ].filter(Boolean);
    if (commentLines.length) {
      await github.rest.issues.createComment({
        owner,
        repo,
        issue_number,
        body: commentLines.join('\n'),
      });
    }
    await github.rest.issues.update({ owner, repo, issue_number, state: 'closed', body });
    core.info(`Closed failure issue #${issue_number} for PR #${pr}.`);
  }
}

async function autoHealFailureIssues({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const { owner, repo } = context.repo;
  const INACTIVITY_HOURS = parseFloat(process.env.AUTO_HEAL_INACTIVITY_HOURS || '24');
  const now = Date.now();
  const q = `repo:${owner}/${repo} is:issue is:open label:ci-failure`;
  const items = github.paginate
    ? await github.paginate(github.rest.search.issuesAndPullRequests, { q, per_page: 100 })
    : (await github.rest.search.issuesAndPullRequests({ q, per_page: 100 })).data.items;
  for (const item of items) {
    const issue_number = item.number;
    const issue = await github.rest.issues.get({ owner, repo, issue_number });
    if (issue.data.state !== 'open') continue;
    let body = issue.data.body || '';
    // Only an explicitly closed PR can retire its association. Unknown/API
    // failures retain the tag, preventing inactivity-only false recovery.
    const tags = [...body.matchAll(/<!-- tracked-pr: (\d+) -->/g)];
    for (const tag of tags) {
      try {
        const pr = await github.rest.pulls.get({ owner, repo, pull_number: Number(tag[1]) });
        if (pr.data.state === 'closed') body = body.replaceAll(tag[0], '');
      } catch (error) {
        core.warning(`Retaining unresolved PR #${tag[1]} association: ${error.message}`);
      }
    }
    if (body !== (issue.data.body || '')) {
      await github.rest.issues.update({ owner, repo, issue_number, body });
    }
    if (/<!-- tracked-pr: \d+ -->/.test(body)) continue;
    const m = body.match(/Last seen:\s*(.+)/i);
    if (!m) continue;
    const lastSeenTs = Date.parse(m[1].trim());
    if (Number.isNaN(lastSeenTs)) continue;
    const hours = (now - lastSeenTs) / 3_600_000;
    if (hours >= INACTIVITY_HOURS) {
      if (!await canAutoCloseFailureIssue(github, { owner, repo, issue_number }, core)) continue;
      const comment = `Auto-heal: no reoccurrence for ${hours.toFixed(1)}h (>= ${INACTIVITY_HOURS}h). Closing.`;
      await github.rest.issues.createComment({ owner, repo, issue_number, body: comment });
      await github.rest.issues.update({ owner, repo, issue_number, state: 'closed' });
      core.info(`Closed healed failure issue #${issue_number}`);
    }
  }
  core.summary.addHeading('Success Run Summary');
  core.summary.addRaw('Checked for stale failure issues and applied auto-heal where applicable.');
  await core.summary.write();
}

async function snapshotFailureIssues({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const { owner, repo } = context.repo;
  // Search indexing may lag the issue writes in this very workflow step.
  const params = { owner, repo, labels: 'ci-failure', state: 'open', per_page: 100 };
  const items = [];
  if (github.paginate) {
    items.push(...await github.paginate(github.rest.issues.listForRepo, params));
  } else {
    for (let page = 1; ; page += 1) {
      const result = await github.rest.issues.listForRepo({ ...params, page });
      items.push(...result.data);
      if (result.data.length < 100) break;
    }
  }
  const issues = [];
  for (const item of items) {
    if (item.pull_request) continue;
    const issue = await github.rest.issues.get({ owner, repo, issue_number: item.number });
    if (issue.data.state !== 'open' || issue.data.pull_request) continue;
    const body = issue.data.body || '';
    const occ = (body.match(/Occurrences:\s*(\d+)/i) || [])[1] || null;
    const lastSeen = (body.match(/Last seen:\s*(.*)/i) || [])[1] || null;
    issues.push({
      number: issue.data.number,
      title: issue.data.title,
      occurrences: occ ? parseInt(occ, 10) : null,
      last_seen: lastSeen,
      url: issue.data.html_url,
      created_at: issue.data.created_at,
      updated_at: issue.data.updated_at,
    });
  }
  fs.mkdirSync('artifacts', { recursive: true });
  fs.writeFileSync(
    path.join('artifacts', 'ci_failures_snapshot.json'),
    JSON.stringify({ generated_at: new Date().toISOString(), monitored_run: {
      id: context.payload?.workflow_run?.id || null,
      attempt: context.payload?.workflow_run?.run_attempt || null,
      head_sha: context.payload?.workflow_run?.head_sha || null,
    }, issues }, null, 2),
  );
  core.info(`Snapshot written with ${issues.length} open failure issues.`);
}

function parsePullNumber(value) {
  const pr = Number(value || 0);
  return Number.isFinite(pr) && pr > 0 ? pr : null;
}

async function applyCiFailureLabel({ github: rawGithub, context, core, prNumber, label }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }
  const pr = parsePullNumber(prNumber ?? process.env.PR_NUMBER);
  if (!pr) {
    core.info('No PR number detected; skipping ci-failure label application.');
    return;
  }

  const { owner, repo } = context.repo;
  const targetLabel = label || 'ci-failure';
  try {
    await github.rest.issues.addLabels({ owner, repo, issue_number: pr, labels: [targetLabel] });
    core.info(`Applied ${targetLabel} label to PR #${pr}.`);
  } catch (error) {
    if (error?.status === 422) {
      core.info(`${targetLabel} label already present on PR #${pr}.`);
    } else {
      throw error;
    }
  }
}

async function removeCiFailureLabel({ github: rawGithub, context, core, prNumber, label }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }
  const pr = parsePullNumber(prNumber ?? process.env.PR_NUMBER);
  if (!pr) {
    core.info('No PR number detected; skipping ci-failure label removal.');
    return;
  }

  const { owner, repo } = context.repo;
  const targetLabel = label || 'ci-failure';
  try {
    await github.rest.issues.removeLabel({ owner, repo, issue_number: pr, name: targetLabel });
    core.info(`Removed ${targetLabel} label from PR #${pr}.`);
  } catch (error) {
    if (error?.status === 404) {
      core.info(`${targetLabel} label not present on PR #${pr}.`);
    } else {
      throw error;
    }
  }
}

async function ensureAutofixComment({ github: rawGithub, context, core }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  } catch (error) {
    core?.warning?.(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const prNumber = parsePullNumber(process.env.PR_NUMBER);
  const headShaRaw = (process.env.HEAD_SHA || '').trim();
  if (!prNumber || !headShaRaw) {
    core.info('Autofix comment prerequisites missing; skipping.');
    return;
  }

  const headShaLower = headShaRaw.toLowerCase();
  const fileListRaw = process.env.FILE_LIST || '';
  const gateUrl = (process.env.GATE_RUN_URL || '').trim();
  const rerunTriggered = /^true$/i.test(process.env.GATE_RERUN_TRIGGERED || '');
  const runId = context.payload?.workflow_run?.id;

  const markerParts = [`head=${headShaLower}`];
  if (runId) {
    markerParts.push(`run=${runId}`);
  }
  const marker = `<!-- autofix-meta: ${markerParts.join(' ')} -->`;

  const { owner, repo } = context.repo;
  const comments = await github.paginate(github.rest.issues.listComments, {
    owner,
    repo,
    issue_number: prNumber,
    per_page: 100,
  });

  const existing = comments.find(comment => {
    const body = (comment.body || '').toLowerCase();
    if (!body.includes('<!-- autofix-meta:')) {
      return false;
    }
    return body.includes(`head=${headShaLower}`);
  });

  if (existing) {
    core.info(`Autofix comment already present for head ${headShaLower}; skipping.`);
    return;
  }

  const files = fileListRaw
    .split(/\r?\n/)
    .map(line => line.trim())
    .filter(Boolean);
  const fileLines = [];
  const MAX_FILES = 30;
  for (const [index, file] of files.entries()) {
    if (index >= MAX_FILES) {
      fileLines.push(`- _${files.length - MAX_FILES} more file(s) omitted_`);
      break;
    }
    fileLines.push(`- \`${file}\``);
  }
  if (!fileLines.length) {
    fileLines.push('- _None reported_');
  }

  const shortSha = headShaRaw.slice(0, 12) || headShaLower.slice(0, 12);
  const lines = [
    marker,
    '### Autofix applied',
    '',
    `* Commit: \`${shortSha}\``,
  ];

  if (gateUrl) {
    lines.push(`* Gate rerun: [View Gate run](${gateUrl})`);
  } else if (rerunTriggered) {
    lines.push('* Gate rerun: triggered (awaiting URL)');
  } else {
    lines.push('* Gate rerun: not triggered');
  }

  lines.push('');
  lines.push('**Files touched**');
  lines.push('');
  lines.push(...fileLines);
  lines.push('');
  lines.push('_Posted automatically by Gate summary._');

  const body = lines.join('\n');
  await github.rest.issues.createComment({ owner, repo, issue_number: prNumber, body });
  core.info(`Posted autofix comment for PR #${prNumber} (${shortSha}).`);
}

// The tracker runs on a Gate workflow_run that it re-resolved, so it needs the context with that run as
// payload.workflow_run. github-script's `context` exposes `repo` and `issue` as getters on its class
// prototype, and an object spread copies own properties only: `{ ...context }` had no `repo`, and every
// helper below that destructures `context.repo` threw "Cannot destructure property 'owner' of 'context.repo'
// as it is undefined" (Maint 46 Post CI failed 30 of 40 runs on main, 2026-11-16..17). Keep the prototype.
function trackedGateContext(context, run) {
  const tracked = Object.assign(Object.create(Object.getPrototypeOf(context)), context);
  tracked.payload = { ...context.payload, workflow_run: run };
  return tracked;
}

module.exports = {
  collectBlockerFacts,
  trackedGateContext,
  discoverWorkflowRuns,
  collectBlockerData,
  prepareGateBlockerPublish,
  upsertGateBlockerComment,
  BLOCKER_API_CALL_BUDGET,
  propagateGateCommitStatus,
  resolveAutofixContext,
  inspectFailingJobs,
  evaluateAutofixRerunGuard,
  ensureAutofixComment,
  resolveGateTrackingContext,
  updateFailureTracker,
  resolveFailureIssuesForRecoveredPR,
  autoHealFailureIssues,
  snapshotFailureIssues,
  applyCiFailureLabel,
  removeCiFailureLabel,
};
