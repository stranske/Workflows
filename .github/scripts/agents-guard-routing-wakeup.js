// @ts-check
'use strict';

const {
  evaluatePullRequestFromGitHub,
  routingLabelsFromRegistry,
  policyFingerprint,
  policyLabelNames,
} = require('./agents-guard-readonly-eval.js');

const WAKEUP_WORKFLOW = '.github/workflows/agents-keepalive-loop.yml';
const GUARD_WORKFLOW = '.github/workflows/agents-guard.yml';
const TIMELINE_QUERY = `
  query ($owner: String!, $repo: String!, $number: Int!) {
    repository(owner: $owner, name: $repo) {
      pullRequest(number: $number) {
        number state headRefOid baseRefOid
        labels(first: 100) { nodes { name } pageInfo { hasNextPage } }
        timelineItems(last: 100, itemTypes: [
          LABELED_EVENT, UNLABELED_EVENT, PULL_REQUEST_COMMIT,
          HEAD_REF_FORCE_PUSHED_EVENT, HEAD_REF_RESTORED_EVENT
        ]) {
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

  if (precedingHead !== head || !change?.id || change.actorId !== actorId ||
      !(Date.parse(change.createdAt) <= Date.parse(createdAt))) {
    throw new Error('The native routing-label event cannot be bound to the wakeup actor and unchanged head.');
  }
  return change;
}

async function evaluateRoutingWakeup({ github, context, core, workflowRef, workflowSha }) {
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
  const [{ data: run }, { data: workflow }] = await Promise.all([
    github.rest.actions.getWorkflowRun({ owner, repo, run_id: wakeup.id }),
    github.rest.actions.getWorkflow({ owner, repo, workflow_id: 'agents-keepalive-loop.yml' }),
  ]);
  const actor = run.actor;
  const subject = run.pull_requests?.length === 1 ? run.pull_requests[0] : null;
  const head = run.head_sha;
  const base = subject?.base?.sha;
  const number = subject?.number;
  if (run.id !== wakeup.id || run.workflow_id !== workflow.id || workflow.path !== WAKEUP_WORKFLOW ||
      run.path !== WAKEUP_WORKFLOW || run.status !== 'completed' || run.event !== 'pull_request' ||
      run.run_attempt !== 1 || run.run_attempt !== wakeup.run_attempt || run.head_sha !== wakeup.head_sha ||
      run.repository?.id !== repository.id || run.head_repository?.id !== repository.id ||
      subject?.base?.repo?.id !== repository.id || subject?.head?.repo?.id !== repository.id ||
      subject.head.sha !== head || subject.head.ref !== run.head_branch ||
      subject.base.ref !== repository.default_branch || !/^[0-9a-f]{40}$/.test(base || '') ||
      !Number.isSafeInteger(number) || number <= 0 ||
      !Number.isSafeInteger(actor?.id) || !actor.login || run.triggering_actor?.id !== actor.id) {
    throw new Error('Native wakeup is not bound to one current same-repository PR head.');
  }

  const readTimeline = async () => {
    const response = await github.graphql(TIMELINE_QUERY, { owner, repo, number });
    return response.repository?.pullRequest;
  };
  const before = await readTimeline();
  const assessment = await evaluatePullRequestFromGitHub({
    github, core, owner, repo, prNumber: number,
    expectedHeadSha: head, expectedBaseSha: base,
    expectedDefaultBranch: repository.default_branch, requireDefaultBase: true,
    actor: actor.login, requireActor: true,
  });
  const routingLabels = routingLabelsFromRegistry(assessment._registryText);
  const input = { routingLabels, head, base, number, actorId: actor.id, createdAt: run.created_at };
  const change = latestRoutingChange({ ...input, pull: before });
  const after = await readTimeline();
  const finalChange = latestRoutingChange({ ...input, pull: after });
  if (change.id !== finalChange.id || after.labels?.pageInfo?.hasNextPage !== false ||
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
