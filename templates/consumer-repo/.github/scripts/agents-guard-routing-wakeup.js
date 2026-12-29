// @ts-check
'use strict';

const {
  evaluatePullRequestFromGitHub,
  routingLabelsFromRegistry,
  policyFingerprint,
  policyLabelNames,
} = require('./agents-guard-readonly-eval.js');

const { createTokenAwareRetry } = require('./github-api-with-retry.js');

const WAKEUP_WORKFLOW = '.github/workflows/agents-keepalive-loop.yml';
const GUARD_WORKFLOW = '.github/workflows/agents-guard.yml';
const TIMELINE_QUERY = `
  query ($owner: String!, $repo: String!, $number: Int!, $cursor: String) {
    repository(owner: $owner, name: $repo) {
      pullRequest(number: $number) {
        number state headRefOid baseRefOid
        labels(first: 100) { nodes { name } pageInfo { hasNextPage } }
        timelineItems(last: 100, before: $cursor, itemTypes: [
          LABELED_EVENT, UNLABELED_EVENT, PULL_REQUEST_COMMIT,
          HEAD_REF_FORCE_PUSHED_EVENT, HEAD_REF_RESTORED_EVENT
        ]) {
          pageInfo { hasPreviousPage startCursor endCursor }
          nodes {
            __typename
            ... on PullRequestCommit { commit { oid } }
            ... on HeadRefForcePushedEvent { afterCommit { oid } }
            ... on LabeledEvent {
              id createdAt label { name }
              actor { ... on User { databaseId } ... on Bot { databaseId } }
            }
            ... on UnlabeledEvent {
              id createdAt label { name }
              actor { ... on User { databaseId } ... on Bot { databaseId } }
            }
          }
        }
      }
    }
  }
`;

function latestRoutingChange({ pull, routingLabels, head, base, number, actorId, createdAt }) {
  const timeline = pull?.timelineItems?.nodes;
  if (pull?.number === number && ['CLOSED', 'MERGED'].includes(pull.state)) {
    return null;
  }
  if (pull?.number !== number || pull?.state !== 'OPEN' ||
      pull?.headRefOid !== head || pull?.baseRefOid !== base || !Array.isArray(timeline)) {
    throw new Error('Native PR timeline does not match the evaluated head and base.');
  }

  let precedingHead;
  let change;
  for (const event of timeline) {
    if (event?.__typename === 'PullRequestCommit') {
      precedingHead = event.commit?.oid;
      change = undefined;
    } else if (event?.__typename === 'HeadRefForcePushedEvent') {
      precedingHead = event.afterCommit?.oid;
      change = undefined;
    } else if (event?.__typename === 'HeadRefRestoredEvent') {
      precedingHead = undefined;
      change = undefined;
    } else if (['LabeledEvent', 'UnlabeledEvent'].includes(event?.__typename)) {
      const label = event.label?.name?.toLowerCase();
      if (routingLabels.has(label)) {
        change = { id: event.id, type: event.__typename, actorId: event.actor?.databaseId,
          label, createdAt: event.createdAt };
      }
    }
  }

  if (!change) return null;
  if (precedingHead !== head || !change.id || !Number.isSafeInteger(change.actorId) ||
      !Number.isFinite(Date.parse(change.createdAt)) || !Number.isFinite(Date.parse(createdAt))) {
    throw new Error('The native routing-label event cannot be bound to the unchanged head.');
  }
  // The producer is a wakeup. Reconcile a real current change without attributing
  // its action to a run whose native metadata does not identify the triggering label.
  return change.actorId === actorId && Date.parse(change.createdAt) <= Date.parse(createdAt)
    ? change
    : null;
}

async function evaluateRoutingWakeup({
  github,
  context,
  core,
  workflowRef,
  workflowSha,
  wakeupWorkflowPath = WAKEUP_WORKFLOW,
  wakeupWorkflowName = 'Agents Keepalive Loop',
}) {
  const { owner, repo } = context.repo;
  const repository = context.payload.repository;
  const defaultRef = `refs/heads/${repository?.default_branch || ''}`;
  if (context.eventName !== 'workflow_run' || context.payload.action !== 'completed' ||
      !repository?.default_branch || context.ref !== defaultRef ||
      workflowRef !== `${owner}/${repo}/${GUARD_WORKFLOW}@${defaultRef}` ||
      !/^[0-9a-f]{40}$/.test(context.sha || '') || workflowSha !== context.sha) {
    throw new Error('The routing-label evaluator must run from the native default-branch Guard revision.');
  }

  const wakeup = context.payload.workflow_run;
  if (!Number.isSafeInteger(wakeup?.id) || wakeup.id <= 0) {
    throw new Error('Native wakeup run ID is missing.');
  }
  const retry = await createTokenAwareRetry({
    github, core, env: {}, task: 'agents-guard-routing-wakeup',
  });
  const [{ data: run }, { data: workflow }] = await Promise.all([
    retry.withRetry((client) => client.rest.actions.getWorkflowRun({ owner, repo, run_id: wakeup.id })),
    retry.withRetry((client) =>
      client.rest.actions.getWorkflow({
        owner,
        repo,
        workflow_id: wakeupWorkflowPath.replace(/^\.github\/workflows\//, ''),
      })),
  ]);
  const actor = run.actor;
  const subject = run.pull_requests?.length === 1 ? run.pull_requests[0] : null;
  const head = run.head_sha;
  const base = subject?.base?.sha;
  const number = subject?.number;
  if (run.id !== wakeup.id || run.workflow_id !== workflow.id || workflow.path !== wakeupWorkflowPath ||
      workflow.name !== wakeupWorkflowName || run.path !== wakeupWorkflowPath ||
      run.status !== 'completed' || run.event !== 'pull_request' ||
      run.run_attempt !== 1 || run.run_attempt !== wakeup.run_attempt || run.head_sha !== wakeup.head_sha ||
      run.repository?.id !== repository.id) {
    throw new Error(
      `Native wakeup does not match the installed ${wakeupWorkflowName} workflow and attempt.`,
    );
  }
  const headRepositoryId = run.head_repository?.id;
  if (Number.isSafeInteger(headRepositoryId) && headRepositoryId > 0 &&
      headRepositoryId !== repository.id) {
    return null;
  }
  if (Array.isArray(run.pull_requests) && run.pull_requests.length === 0) {
    // GitHub drops the PR association once the PR merges. Look up the PRs for the head
    // commit: end quietly when all of them are finished, otherwise keep failing closed.
    const pulls = await retry.withRetry((client) => client.paginate(
      client.rest.repos.listPullRequestsAssociatedWithCommit,
      { owner, repo, commit_sha: head, per_page: 100 },
    ));
    if (Array.isArray(pulls) && pulls.length > 0 &&
        pulls.every((pull) => pull?.state === 'closed' || Boolean(pull?.merged_at))) {
      core?.info?.(`Routing wakeup run ${run.id} ends: every PR for head ${head} ` +
        `is merged or closed (${pulls.map((pull) => `#${pull.number}`).join(', ')}).`);
      return null;
    }
  }
  if (headRepositoryId !== repository.id ||
      subject?.base?.repo?.id !== repository.id || subject?.head?.repo?.id !== repository.id ||
      subject.head.sha !== head || subject.head.ref !== run.head_branch ||
      subject.base.ref !== repository.default_branch || !/^[0-9a-f]{40}$/.test(base || '') ||
      !Number.isSafeInteger(number) || number <= 0 ||
      !Number.isSafeInteger(actor?.id) || !actor.login || run.triggering_actor?.id !== actor.id) {
    throw new Error('Native wakeup is not bound to one current same-repository PR head.');
  }

  const hasHeadAnchor = (nodes) => nodes.some((event) =>
    (event?.__typename === 'PullRequestCommit' && event.commit?.oid === head) ||
    (event?.__typename === 'HeadRefForcePushedEvent' && event.afterCommit?.oid === head));
  const readTimeline = async () => {
    let pull;
    let nodes = [];
    let cursor;
    for (;;) {
      const response = await retry.withRetry(
        (client) => client.graphql(TIMELINE_QUERY, { owner, repo, number, cursor }),
      );
      const page = response.repository?.pullRequest;
      if (!page) return page;
      const pageNodes = page.timelineItems?.nodes || [];
      nodes = [...pageNodes, ...nodes];
      pull = { ...page, timelineItems: { ...page.timelineItems, nodes } };
      const pageInfo = page.timelineItems?.pageInfo;
      if (hasHeadAnchor(nodes) || !pageInfo?.hasPreviousPage) break;
      cursor = pageInfo.startCursor || pageInfo.endCursor;
      if (!cursor) break;
    }
    return pull;
  };
  const before = await readTimeline();
  if (before?.number === number && ['CLOSED', 'MERGED'].includes(before.state)) {
    return null;
  }
  const { data: registry } = await retry.withRetry((client) => client.rest.repos.getContent({
    owner, repo, path: '.github/agents/registry.yml', ref: base,
  }));
  if (registry?.type !== 'file' || registry.encoding !== 'base64') {
    throw new Error('Trusted base registry is unavailable for the routing wakeup.');
  }
  const routingLabels = routingLabelsFromRegistry(Buffer.from(registry.content, 'base64').toString('utf8'));
  const input = { routingLabels, head, base, number, actorId: actor.id, createdAt: run.created_at };
  const change = latestRoutingChange({ ...input, pull: before });
  if (!change) return null;
  const assessment = await evaluatePullRequestFromGitHub({
    github, core, owner, repo, prNumber: number,
    expectedHeadSha: head, expectedBaseSha: base,
    expectedDefaultBranch: repository.default_branch, requireDefaultBase: true,
    actor: actor.login, requireActor: true,
  });
  const after = await readTimeline();
  const finalChange = latestRoutingChange({ ...input, pull: after });
  if (change.id !== finalChange?.id || after.labels?.pageInfo?.hasNextPage !== false ||
      policyFingerprint(policyLabelNames(after.labels.nodes, routingLabels)) !==
        assessment.policyFingerprint ||
      assessment.policyLabels.includes(change.label) !== (change.type === 'LabeledEvent')) {
    throw new Error('Native routing-label evidence changed before Guard publication.');
  }
  return {
    assessment,
    evidence: {
      pr: number, head, base, actorId: actor.id, actor: actor.login, wakeupRunId: run.id,
      change, policyFingerprint: assessment.policyFingerprint, blocked: assessment.blocked,
      authorLogin: assessment.attribution.authorLogin,
      authorAssociation: assessment.attribution.authorAssociation,
      hasCodeownerApproval: assessment.evaluation.hasCodeownerApproval,
      failureReasons: assessment.evaluation.failureReasons,
    },
  };
}

module.exports = { evaluateRoutingWakeup, latestRoutingChange };
