'use strict';

const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { createTokenAwareRetry } = require('./github-api-with-retry.js');

const GATE_PATH = '.github/workflows/pr-00-gate.yml';
const PROMOTION_MARKER = /<!--\s*dependency-repair-promotion:v1\b/;
const POSITIVE_INTEGER = /^[1-9]\d*$/;
const FULL_SHA = /^[a-f0-9]{40}$/;
const BOT_LOGINS = new Set(['renovate[bot]', 'dependabot[bot]']);
const ROUTING_LABELS = new Set([
  'dependency:repair-promotion', 'workflow:source-dependabot', 'workflow_source_dependabot',
]);
const LIMIT = 50;
const HOUR = 60 * 60 * 1000;
const SCHEDULE_OFFSET = 17 * 60 * 1000;

function prNumber(value) {
  const number = Number(value);
  if (!POSITIVE_INTEGER.test(String(value)) || !Number.isSafeInteger(number)) {
    throw new Error('PR number must be a positive safe integer');
  }
  return number;
}

function localSubject(pr, repository) {
  return Boolean(
    repository.id && repository.default_branch
      && pr.head?.repo?.id === repository.id
      && pr.base?.repo?.id === repository.id
      && pr.base.ref === repository.default_branch
      && pr.head.ref,
  );
}

function localTarget(pr, repository) {
  return pr.state === 'open' && localSubject(pr, repository);
}

function isCandidate(pr) {
  return BOT_LOGINS.has(pr.user?.login)
    || /^(renovate|dependabot)\//.test(pr.head.ref)
    || PROMOTION_MARKER.test(pr.body || '');
}

function bindPull(pr, repository, number, head, expectedHeadRef) {
  if (
    !localTarget(pr, repository) || pr.number !== number
    || !FULL_SHA.test(head) || pr.head.sha !== head
    || (expectedHeadRef && pr.head.ref !== expectedHeadRef)
  ) {
    throw new Error('Live PR repository, state, base or exact head does not match the selected subject');
  }
  return isCandidate(pr) ? { number, head } : null;
}

function gateSubject({ payload, repository, run, attempt, workflow }) {
  const event = payload.workflow_run;
  if (
    !event || !Number.isSafeInteger(event.id) || event.id <= 0
    || !Number.isSafeInteger(event.run_attempt) || event.run_attempt <= 0
    || typeof event.head_branch !== 'string'
    || !Number.isSafeInteger(workflow.id) || workflow.id <= 0
    || workflow.name !== 'Gate' || workflow.path !== GATE_PATH
    || event.workflow_id !== workflow.id || payload.workflow?.id !== workflow.id
    || [event, run, attempt].some(row => (
      row?.id !== event.id || row.run_attempt !== event.run_attempt
      || row.event !== 'pull_request' || row.status !== 'completed'
      || row.workflow_id !== workflow.id || row.path !== GATE_PATH
      || row.repository?.id !== repository.id || row.head_repository?.id !== repository.id
      || !FULL_SHA.test(row.head_sha) || row.head_sha !== event.head_sha
      || !row.head_branch || row.head_branch !== event.head_branch
    ))
  ) {
    throw new Error('Native Gate run identity, completed attempt or exact head is unavailable');
  }
  const associations = [event, run, attempt].map(row => row.pull_requests);
  if (associations.every(rows => Array.isArray(rows) && rows.length === 0)) return null;
  if (associations.some(rows => !Array.isArray(rows) || rows.length !== 1)) {
    // One view lost its association while another still names a single PR, as happens
    // when the PR merges between the event and the API reads. Keep the named
    // association as an anchor for the commit lookup.
    const named = associations.filter(rows => Array.isArray(rows) && rows.length === 1);
    if (associations.every(rows => Array.isArray(rows) && rows.length <= 1) && named.length > 0) {
      const [pr] = named[0];
      if (named.every(([row]) => (
        row?.number === pr?.number && row?.head?.sha === event.head_sha
        && row.head.ref === event.head_branch && row.head.repo?.id === repository.id
        && row.base?.repo?.id === repository.id && row.base.ref === repository.default_branch
      ))) {
        return { finishedCheck: prNumber(pr.number), head: event.head_sha };
      }
    }
    throw new Error('Native Gate run does not identify exactly one pull request');
  }
  const number = prNumber(associations[0][0].number);
  if (associations.some(([pr]) => (
    pr.number !== number || pr.base?.repo?.id !== repository.id
    || pr.base.ref !== repository.default_branch || pr.head?.repo?.id !== repository.id
    || pr.head.ref !== event.head_branch || !FULL_SHA.test(pr.head.sha)
  ))) {
    throw new Error('Native Gate association does not match the run PR, repository, refs and head');
  }
  return {
    number,
    head: event.head_sha,
    headRef: event.head_branch,
    associationHeads: associations.map(([pr]) => pr.head.sha),
  };
}

function obsoleteGateSubject(pr, repository, request) {
  const sameSubject = localSubject(pr, repository) && pr.number === request.number
    && pr.head.ref === request.headRef && FULL_SHA.test(pr.head.sha);

  // GitHub can refresh the nested PR projection while the run head stays fixed.
  if (request.associationHeads.some(sha => (
    sha !== request.head && (!sameSubject || sha !== pr.head.sha)
  ))) {
    throw new Error('Native Gate association head matches neither the Gate run nor the live PR');
  }

  return sameSubject && (pr.state === 'closed'
    || (pr.state === 'open' && pr.head.sha !== request.head));
}

function reconciliationWindow(run, context, repository) {
  const created = Date.parse(run.created_at);
  if (run.id !== context.runId || run.event !== 'schedule'
      || run.path !== '.github/workflows/pr-46-dependency-repair-contract.yml'
      || run.repository?.id !== repository.id || run.head_branch !== repository.default_branch
      || run.head_sha !== context.sha || !Number.isFinite(created)) {
    throw new Error('Native reconciliation run identity or creation time is unavailable');
  }
  const end = Math.floor((created - SCHEDULE_OFFSET) / HOUR) * HOUR + SCHEDULE_OFFSET;
  return { start: end - HOUR, end };
}

async function hasRoutingEdit(events, { start, end }) {
  for await (const page of events) {
    for (const event of page) {
      if (!['labeled', 'unlabeled'].includes(event.event) || !ROUTING_LABELS.has(event.label?.name)) continue;
      const time = Date.parse(event.created_at);
      if (!Number.isFinite(time)) throw new Error('Controlled label event is missing its GitHub timestamp');
      if (time >= start && time < end) return true;
    }
  }
  return false;
}

async function resolveTargets({
  context, getRun, getAttempt, getWorkflow, loadPull, listPulls, listOpenPullsByHead, listTimeline, manual,
  listPullsForCommit, log = console.log,
}) {
  const { eventName, payload, ref } = context;
  const repository = payload.repository;
  if (!repository?.default_branch || ref !== `refs/heads/${repository.default_branch}`) {
    throw new Error('PR 46 must evaluate from the repository default branch');
  }

  if (eventName === 'schedule') {
    const window = reconciliationWindow(await getRun(context.runId), context, repository);
    const targets = [];
    let recentPromotions = 0;
    for await (const page of listPulls(repository.default_branch)) {
      for (const pr of page) {
        const updated = Date.parse(pr.updated_at);
        if (!Number.isFinite(updated)) throw new Error('Open PR is missing its GitHub updated timestamp');
        if (updated < window.start) return targets;
        if (!localTarget(pr, repository) || !PROMOTION_MARKER.test(pr.body || '')) continue;
        recentPromotions += 1;
        if (recentPromotions > LIMIT) {
          throw new Error(`More than ${LIMIT} recently changed promotions. Use exact-head manual evaluation.`);
        }
        const number = prNumber(pr.number);
        if (!(await hasRoutingEdit(listTimeline(number), window))) continue;
        if (!FULL_SHA.test(pr.head.sha)) throw new Error(`PR #${number} has no full head SHA`);
        targets.push({ number, head: pr.head.sha });
      }
    }
    return targets;
  }

  let request;
  let pr;
  if (eventName === 'workflow_dispatch') {
    request = { number: prNumber(manual.number), head: manual.head };
    if (!FULL_SHA.test(request.head)) throw new Error('Expected head must be a full lowercase SHA');
  } else if (eventName === 'workflow_run') {
    const event = payload.workflow_run;
    if (event?.event !== 'pull_request') return [];
    if (!event.head_repository?.id) throw new Error('Native Gate event has no head repository');
    if (event.head_repository.id !== repository.id) return [];
    const associations = event.pull_requests;
    if (associations?.length === 1 && associations[0].base?.repo?.id === repository.id
        && associations[0].base.ref && associations[0].base.ref !== repository.default_branch) return [];
    if (associations?.length === 1 && associations[0].head?.sha === event.head_sha) {
      const candidate = associations[0];
      pr = await loadPull(prNumber(candidate.number));
      if (localTarget(pr, repository) && pr.head.sha === candidate.head.sha && !isCandidate(pr)) {
        return [];
      }
    }
    const [run, attempt, workflow] = await Promise.all([
      getRun(prNumber(event.id)),
      getAttempt(prNumber(event.id), prNumber(event.run_attempt)),
      getWorkflow(),
    ]);
    request = gateSubject({ payload, repository, run, attempt, workflow });
    if (request === null) {
      // An empty association cannot select a PR. Prove the branch has no open PR
      // before treating the notification as obsolete.
      const response = await listOpenPullsByHead(event.head_branch, repository.default_branch);
      if (response?.status !== 200 || !Array.isArray(response.data)
          || response.data.length !== 0 || !response.headers || response.headers.link) {
        throw new Error('Native Gate run has no PR association and the exact open-PR lookup did not return an empty result');
      }
      return [];
    }
  } else {
    throw new Error('Unsupported PR 46 event');
  }
  if (request.finishedCheck) {
    const pulls = await listPullsForCommit(request.head);
    if (Array.isArray(pulls) && pulls.every(pull => pull?.state === 'closed')
        && pulls.some(pull => pull.number === request.finishedCheck)) {
      log(`Native Gate run ends: every PR for head ${request.head} is merged or closed.`);
      return [];
    }
    throw new Error('Native Gate run does not identify exactly one pull request');
  }
  pr ??= await loadPull(request.number);
  if (eventName === 'workflow_run' && obsoleteGateSubject(pr, repository, request)) return [];
  if (pr.head?.repo?.id && pr.head.repo.id !== repository.id) return [];
  const target = bindPull(pr, repository, request.number, request.head, request.headRef);
  return target ? [target] : [];
}

async function runExactDependencyContract({ context, github, core, env = process.env, execFile = execFileSync }) {
  const { repository } = context.payload;
  const allowedEvents = ['workflow_run', 'workflow_dispatch', 'schedule'];
  if (!allowedEvents.includes(context.eventName) || !repository?.id
      || !repository.default_branch || context.ref !== `refs/heads/${repository.default_branch}`) {
    throw new Error('Explicit PR 46 subjects require a default-branch evaluator run');
  }

  const number = prNumber(env.PR_NUMBER);
  const head = env.EXPECTED_HEAD;
  if (!FULL_SHA.test(head || '')) throw new Error('Expected head must be a full lowercase SHA');
  const retry = await createTokenAwareRetry({
    github,
    core,
    // The GitHub Script client is already authenticated with the workflow token.
    env: {},
    task: 'dependency-repair-contract',
  });
  const { data: pr } = await retry.withRetry((client) =>
    client.rest.pulls.get({ ...context.repo, pull_number: number }),
  );
  if (!bindPull(pr, repository, number, head)) return;

  const contract = require('./dependency-repair-contract.js');
  const sourceRoot = path.join(env.GITHUB_WORKSPACE, 'contract-source');
  const git = (dir, args) => execFile('git', ['-C', dir, ...args], { encoding: 'utf8' }).trim();
  const validatorSha = git(sourceRoot, ['rev-parse', 'HEAD']);
  if (!FULL_SHA.test(validatorSha) || (env.GITHUB_REPOSITORY === 'stranske/Workflows'
      && validatorSha !== env.GITHUB_WORKFLOW_SHA)) {
    throw new Error('Trusted validator is not at the reviewed workflow revision');
  }

  const report = async (status, kind) => {
    const receipt = {
      status, kind, pr: number, head, repository: env.GITHUB_REPOSITORY,
      labels: pr.labels?.map(label => label.name).filter(name => ROUTING_LABELS.has(name)) || [],
      event: context.eventName, gate_run: context.payload.workflow_run?.id || null,
      run_id: context.runId, run_attempt: Number(env.GITHUB_RUN_ATTEMPT),
      workflow_sha: env.GITHUB_WORKFLOW_SHA, validator_sha: validatorSha,
    };
    const serialized = JSON.stringify(receipt);
    core.info(`PR46_PROVENANCE ${serialized}`);
    core.setOutput('provenance', serialized);
    await core.summary.addHeading('PR 46 provenance receipt', 2)
      .addCodeBlock(serialized, 'json').write();
  };

  const body = pr.body || '';
  const marker = contract.parsePromotionMarker(body);
  if (PROMOTION_MARKER.test(body) && !marker) {
    await report('rejected', 'promotion');
    core.setFailed('Promotion marker is malformed');
    return;
  }

  const source = Number(marker?.source_pr);
  const usePromotionHistory = marker && !contract.validateMarker(marker).length
    && contract.hasPromotionTrustLabels(pr.labels) && Number.isSafeInteger(source) && source !== number;
  const repoPath = fs.mkdtempSync(path.join(env.RUNNER_TEMP, 'pr46-objects-'));
  try {
    git(repoPath, ['init', '--bare', '--quiet']);
    git(repoPath, ['remote', 'add', 'origin', `${env.GITHUB_SERVER_URL}/${env.GITHUB_REPOSITORY}.git`]);
    const refspec = target => `+refs/pull/${target}/head:refs/remotes/pull/${target}`;
    const refs = [refspec(number)];
    if (usePromotionHistory) refs.push(refspec(source));
    const depth = usePromotionHistory ? '251' : '1';
    const filter = usePromotionHistory ? 'blob:none' : 'tree:0';
    git(repoPath, ['fetch', '--no-tags', '--quiet', `--depth=${depth}`, `--filter=${filter}`, 'origin', ...refs]);
    const actual = git(repoPath, ['rev-parse', `refs/remotes/pull/${number}^{commit}`]);
    if (actual !== head) throw new Error('Fetched PR Git object does not match the expected head');
    git(repoPath, ['update-ref', '--no-deref', 'HEAD', head]);

    const result = await contract.runDependencyRepairContract({
      github: retry.github, core, repoPath,
      withRetry: retry.withRetry,
      paginateWithRetry: retry.paginateWithRetry,
      context: { repo: context.repo, payload: { ...context.payload, pull_request: pr } },
    });
    if (result.kind === 'unrelated' || result.kind === 'not-a-pull-request') {
      throw new Error('PR eligibility changed during provenance evaluation');
    }
    await report(result.blocked ? 'rejected' : 'passed', result.kind);
  } finally {
    fs.rmSync(repoPath, { recursive: true, force: true });
  }
}

module.exports = { resolveTargets, runExactDependencyContract };
