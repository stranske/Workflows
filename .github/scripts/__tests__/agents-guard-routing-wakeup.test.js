'use strict';

const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const test = require('node:test');
const { evaluateRoutingWakeup } = require('../agents-guard-routing-wakeup.js');

// Native Keepalive run 45924386306 and Workflows #5304 timeline records.
const head = '3f1527d0b30a42fc2a653979a6d404279a0baaf9';
const base = '27665552cfa03a629577c1d4266ca8323bb5ef4e';
const repoId = 1117447156;
const actor = { id: 23046322, login: 'stranske' };
const labelEvent = {
  __typename: 'LabeledEvent',
  id: 'LE_lADOQprj9M8AAAABi6tFeM8AAAAItsWqIQ',
  createdAt: '2026-11-27T01:45:26Z',
  actor: { databaseId: actor.id },
  label: { name: 'agent:auto' },
};

function fixture({ updateRun = () => {}, updateTimeline = () => {} } = {}) {
  const workflow = { id: 218465302, path: '.github/workflows/agents-keepalive-loop.yml' };
  const repo = { id: repoId, full_name: 'stranske/Workflows', default_branch: 'main' };
  const pr = {
    id: 5519741750, number: 5304, state: 'open', changed_files: 1,
    user: { login: 'contributor' }, author_association: 'CONTRIBUTOR',
    base: { ref: 'main', sha: base, repo },
    head: { ref: 'orch/issue-5303', sha: head, repo },
  };
  const run = {
    id: 45924386306, workflow_id: workflow.id, path: workflow.path, event: 'pull_request',
    status: 'completed', run_attempt: 1, head_sha: head, head_branch: pr.head.ref,
    created_at: '2026-11-27T01:45:28Z', repository: repo, head_repository: repo,
    actor, triggering_actor: actor, pull_requests: [pr],
  };
  const context = {
    repo: { owner: 'stranske', repo: 'Workflows' }, ref: 'refs/heads/main',
    eventName: 'workflow_run', sha: '2e4ce5198c22397a40d90c40eeca4264ed65f83e',
    payload: { action: 'completed', repository: repo, workflow_run: { ...run } },
  };
  const timeline = {
    number: 5304, state: 'OPEN', headRefOid: head, baseRefOid: base,
    labels: { nodes: [{ name: 'agent:auto' }], pageInfo: { hasNextPage: false } },
    timelineItems: {
      nodes: [{ __typename: 'PullRequestCommit', commit: { oid: head } }, labelEvent],
    },
  };
  updateRun(run);
  let timelineReads = 0;
  const github = {
    paginate: async (method, parameters) => (await method(parameters)).data,
    graphql: async () => {
      const pullRequest = structuredClone(timeline);
      updateTimeline(pullRequest, ++timelineReads);
      return { repository: { pullRequest } };
    },
    rest: {
      actions: {
        getWorkflow: async () => ({ data: workflow }),
        getWorkflowRun: async () => ({ data: run }),
      },
      pulls: {
        get: async () => ({ data: pr }),
        listFiles: async () => ({ data: [{ filename: 'docs/guide.md', status: 'modified' }] }),
        listReviews: async () => ({ data: [] }),
      },
      issues: { listLabelsOnIssue: async () => ({ data: [{ name: 'agent:auto' }] }) },
      repos: {
        getContent: async ({ path, ref }) => {
          assert.equal(ref, base);
          const text = path === '.github/agents/registry.yml'
            ? 'agents:\n  codex:\n    enabled: true\n'
            : 'docs/ @stranske\n';
          return { data: { type: 'file', encoding: 'base64', content: Buffer.from(text).toString('base64') } };
        },
      },
    },
  };
  return {
    github, context, workflowSha: context.sha,
    workflowRef: 'stranske/Workflows/.github/workflows/agents-guard.yml@refs/heads/main',
  };
}

test('recomputes policy from a native routing-label wakeup on an unchanged PR head', async () => {
  const { assessment, evidence } = await evaluateRoutingWakeup(fixture());
  assert.equal(assessment.state, 'success');
  assert.equal(assessment.readOnly, true);
  assert.equal(evidence.wakeupRunId, 45924386306);
  assert.equal(evidence.head, head);
  assert.equal(evidence.base, base);
  assert.equal(evidence.actorId, actor.id);
  assert.equal(evidence.change.id, labelEvent.id);
});

test('rejects the routing wakeup when the GitHub PR association moved to a different head', async () => {
  const subject = fixture({ updateRun: (run) => {
    // Workflows run 47133625809 retained its old run head after its PR advanced.
    run.pull_requests = [{ ...run.pull_requests[0],
      head: { ...run.pull_requests[0].head, sha: 'bbe9197a9cee9f4836e2f72d61d4235e26c32823' } }];
  } });
  await assert.rejects(evaluateRoutingWakeup(subject), /not bound to one current/);
});

test('wakeup for a merged PR ends without error', async () => {
  const lookups = [];
  const withLookup = (subject, pulls) => {
    subject.github.rest.repos.listPullRequestsAssociatedWithCommit = async (parameters) => {
      lookups.push(parameters);
      return { data: pulls };
    };
    return subject;
  };
  const noAssociation = (run) => { run.pull_requests = []; };
  const merged = { number: 5304, state: 'closed', merged_at: '2026-11-27T02:00:00Z' };
  const closed = { number: 5305, state: 'closed', merged_at: null };

  // GitHub returns no pull request once the PR merged; every PR for the head is finished.
  const result = await evaluateRoutingWakeup(
    withLookup(fixture({ updateRun: noAssociation }), [merged, closed]),
  );
  assert.equal(result, null);
  assert.deepEqual(lookups.map(({ commit_sha: sha }) => sha), [head]);

  // An open PR with another head still fails closed.
  const otherHead = fixture({ updateRun: (run) => {
    run.pull_requests = [{ ...run.pull_requests[0],
      head: { ...run.pull_requests[0].head, sha: 'bbe9197a9cee9f4836e2f72d61d4235e26c32823' } }];
  } });
  await assert.rejects(evaluateRoutingWakeup(withLookup(otherHead, [merged])), /not bound to one current/);

  // No association and a PR for the head that is still open, or none at all, also fails closed.
  for (const pulls of [[merged, { number: 5306, state: 'open', merged_at: null }], []]) {
    await assert.rejects(
      evaluateRoutingWakeup(withLookup(fixture({ updateRun: noAssociation }), pulls)),
      /not bound to one current/,
    );
  }
});

test('rejects unrelated, rerun, and feature-ref wakeups', async () => {
  for (const fields of [{ path: '.github/workflows/pr-00-gate.yml' }, { run_attempt: 2 }, { event: 'workflow_run' }]) {
    await assert.rejects(
      evaluateRoutingWakeup(fixture({ updateRun: (run) => Object.assign(run, fields) })),
      /does not match the installed Keepalive workflow/,
    );
  }
  const subject = fixture();
  subject.context.ref = 'refs/heads/feature';
  await assert.rejects(evaluateRoutingWakeup(subject), /native default-branch Guard revision/);
});

test('rejects a changed head, actor or later routing-label event before publication', async () => {
  for (const update of [
    (pull) => pull.timelineItems.nodes.push({ __typename: 'PullRequestCommit', commit: { oid: 'a'.repeat(40) } }),
    (pull) => { pull.timelineItems.nodes[1].actor = { databaseId: 42 }; },
    (pull) => pull.timelineItems.nodes.push({
      ...labelEvent, id: 'different-event', createdAt: '2026-11-27T01:45:31Z',
    }),
  ]) {
    const subject = fixture({ updateTimeline: (pull, reads) => {
      if (reads === 2) update(pull);
    } });
    await assert.rejects(evaluateRoutingWakeup(subject), /evidence changed before Guard publication/);
  }
});

test('rejects a policy label that changes after the REST assessment', async () => {
  const subject = fixture({ updateTimeline: (pull, reads) => {
    if (reads === 2) pull.labels.nodes.push({ name: 'agents:allow-change' });
  } });
  await assert.rejects(evaluateRoutingWakeup(subject), /evidence changed before Guard publication/);
});

const syncEvent = {
  ...labelEvent,
  id: 'sync-event',
  createdAt: '2026-11-27T01:45:27Z',
  label: { name: 'sync:delivery-ready' },
};

test('cleanly skips a native non-routing-only wakeup and a fork', async () => {
  const onlySync = fixture({ updateTimeline: (pull) => {
    pull.timelineItems.nodes[1] = syncEvent;
  } });
  assert.equal(await evaluateRoutingWakeup(onlySync), null);

  const fork = fixture({ updateRun: (run) => {
    run.head_repository = { id: 42, full_name: 'someone/Workflows' };
    run.pull_requests = [];
  } });
  assert.equal(await evaluateRoutingWakeup(fork), null);
});

test('paginates backward past 100 label events to find the unchanged head anchor', async () => {
  const subject = fixture();
  const labels = Array.from({ length: 150 }, (_, i) => ({
    ...labelEvent, id: `label-event-${i}`, createdAt: '2026-11-27T01:45:26Z',
  }));
  const full = [{ __typename: 'PullRequestCommit', commit: { oid: head } }, ...labels];
  let calls = 0;
  subject.github.graphql = async (query, variables) => {
    calls += 1;
    const end = variables?.cursor ? Number(variables.cursor) : full.length;
    const start = Math.max(0, end - 100);
    return { repository: { pullRequest: {
      number: 5304, state: 'OPEN', headRefOid: head, baseRefOid: base,
      labels: { nodes: [{ name: 'agent:auto' }], pageInfo: { hasNextPage: false } },
      timelineItems: { nodes: structuredClone(full.slice(start, end)),
        pageInfo: { hasPreviousPage: start > 0, startCursor: String(start), endCursor: String(end) } },
    } } };
  };
  const { assessment, evidence } = await evaluateRoutingWakeup(subject);
  assert.equal(assessment.state, 'success');
  assert.equal(evidence.change.id, 'label-event-149');
  assert.ok(calls >= 4, `expected pagination on both reads, got ${calls} calls`);
});

test('rapid routing and sync labels can reconcile the real current same-head event', async () => {
  const subject = fixture({ updateTimeline: (pull) => pull.timelineItems.nodes.push(syncEvent) });
  const { assessment, evidence } = await evaluateRoutingWakeup(subject);
  assert.equal(assessment.state, 'success');
  assert.equal(evidence.change.id, labelEvent.id);
  assert.equal(evidence.head, head);
});

function lmsReceiverTimelineFixture({ changedPolicy = false } = {}) {
  const root = join(__dirname, '../../..');
  const text = readFileSync(join(root, 'templates/consumer-repo/.github/workflows/agents-guard.yml'), 'utf8');
  const marker = '          script: &resolve_lms_evidence |\n';
  const start = text.indexOf(marker) + marker.length;
  const end = text.indexOf('\n  guard:', start);
  assert.ok(start >= marker.length && end > start);
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const preflight = new AsyncFunction('github', 'context', 'core', 'require', 'process',
    text.slice(start, end).split('\n').map(line => line.slice(12)).join('\n'));
  const trustedPrefix = './.health45-trusted-helpers/.github/scripts/';
  const loadTrusted = name => {
    assert.ok(name.startsWith(trustedPrefix));
    return require(join(root, '.github/scripts', name.slice(trustedPrefix.length)));
  };

  // Native LMS Event Hub run 46815483677 and open #891. The label history is modeled.
  const repository = { id: 1248800035, full_name: 'stranske/learning-management-system', default_branch: 'main' };
  const workflow = { id: 282663604, name: 'Agents PR Event Hub', path: '.github/workflows/agents-80-pr-event-hub.yml' };
  const headSha = '140478117fd935c69deb76ee64cd21a8c5583424';
  const baseSha = '83c2befe3a4056907db2c9dc22756dbb2951c099';
  const pr = {
    number: 891, state: 'open', changed_files: 1,
    user: { login: 'stranske' }, author_association: 'OWNER',
    head: { sha: headSha, ref: 'deps/sync-dev-versions-603944739f05', repo: repository },
    base: { sha: baseSha, ref: 'main', repo: repository },
  };
  const run = {
    id: 46815483677, workflow_id: workflow.id, path: workflow.path, event: 'pull_request',
    status: 'completed', run_attempt: 1, head_sha: headSha, head_branch: pr.head.ref,
    created_at: '2026-12-02T05:13:08Z', repository, head_repository: repository,
    actor, triggering_actor: actor, pull_requests: [pr],
  };
  const sha = '89f5c9b84d4b7f0b605101b5dff323fc971a8846';
  const context = {
    repo: { owner: 'stranske', repo: 'learning-management-system' },
    ref: 'refs/heads/main', sha, eventName: 'workflow_run',
    payload: { action: 'completed', repository, workflow, workflow_run: run },
  };
  const label = { name: 'agent:codex' };
  const routeEvent = { ...labelEvent, label, id: 'modeled-existing-head-route', createdAt: run.created_at };
  const olderRows = Array.from({ length: 120 }, (_, number) => ({
    ...routeEvent, label: { name: 'dependencies' }, id: `non-policy-${number}`,
  }));
  const fullTimeline = [{ __typename: 'PullRequestCommit', commit: { oid: headSha } }, ...olderRows, routeEvent];
  const cursors = [];
  let snapshots = 0;
  const github = {
    paginate: async (method, arguments_) => (await method(arguments_)).data,
    graphql: async (_query, { cursor }) => {
      cursors.push(cursor ?? null);
      if (!cursor) snapshots += 1;
      const right = cursor ? Number(cursor) : fullTimeline.length;
      const left = Math.max(0, right - 100);
      const labels = changedPolicy && snapshots > 1 ? [label, { name: 'agents:allow-change' }] : [label];
      return { repository: { pullRequest: {
        number: pr.number, state: 'OPEN', headRefOid: headSha, baseRefOid: baseSha,
        labels: { nodes: labels, pageInfo: { hasNextPage: false } },
        timelineItems: {
          nodes: structuredClone(fullTimeline.slice(left, right)),
          pageInfo: { hasPreviousPage: left > 0, startCursor: String(left) },
        },
      } } };
    },
    rest: {
      actions: {
        getWorkflow: async () => ({ data: workflow }),
        getWorkflowRun: async () => ({ data: run }),
      },
      pulls: {
        get: async () => ({ data: pr }),
        listFiles: async () => ({ data: [{ filename: 'requirements.lock', status: 'modified' }] }),
        listReviews: async () => ({ data: [] }),
      },
      issues: { listLabelsOnIssue: async () => ({ data: [label] }) },
      repos: {
        getContent: async ({ ref, path }) => {
          assert.equal(ref, baseSha);
          const content = path === '.github/agents/registry.yml'
            ? 'agents:\n  codex:\n    enabled: true\n' : '* @stranske\n';
          return { data: { type: 'file', encoding: 'base64', content: Buffer.from(content).toString('base64') } };
        },
      },
    },
  };
  const outputs = {};
  const core = { info() {}, setOutput: (key, value) => { outputs[key] = value; } };
  const env = { GITHUB_WORKFLOW_SHA: sha,
    GITHUB_WORKFLOW_REF: repository.full_name + '/.github/workflows/agents-guard.yml@refs/heads/main' };
  return { outputs, cursors, check: () => preflight(github, context, core, loadTrusted, { env }) };
}

test('LMS receiver finds the unchanged head on a preceding native timeline page', async () => {
  const h = lmsReceiverTimelineFixture();
  await h.check();
  assert.equal(h.outputs.head_sha, '140478117fd935c69deb76ee64cd21a8c5583424');
  assert.equal(JSON.parse(h.outputs.evidence).change.id, 'modeled-existing-head-route');
  assert.deepEqual(h.cursors, [null, '22', null, '22']);
});

test('LMS receiver fails closed if native labels change between paginated snapshots', async () => {
  const h = lmsReceiverTimelineFixture({ changedPolicy: true });
  await assert.rejects(h.check(), /routing-label evidence changed before Guard publication/);
  assert.deepEqual(h.outputs, {});
});
