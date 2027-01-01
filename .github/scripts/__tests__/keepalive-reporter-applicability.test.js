'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const {
  classifyReporterRun,
  parseOwnerAttempt,
  recoverReporterAuthority,
  replayReporterAuthority,
} = require('../keepalive_reporter_applicability.js');
const {
  formatStateComment,
  loadKeepaliveState,
  projectRecoveredAuthorityState,
} = require('../keepalive_state.js');

const root = path.resolve(__dirname, '../../..');
const head = 'a'.repeat(40);
const run = { id: 12345, run_attempt: 2, head_sha: head, pull_requests: [] };
const sources = [
  '.github/workflows/agents-keepalive-loop.yml',
  'templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml',
];

function setup(source, title, overrides = {}, prepareProducer = (text) => text) {
  const pathInRepo = source.replace(/^templates\/consumer-repo\//, '');
  const producer = Buffer.from(prepareProducer(fs.readFileSync(path.join(root, source), 'utf8')));
  let reads = 0;
  const github = {
    rest: {
      actions: { getWorkflowRun: async () => {
        reads += 1;
        return { data: { ...run, event: 'workflow_dispatch', path: pathInRepo,
          display_title: title, ...overrides } };
      } },
      repos: { getContent: async () => {
        reads += 1;
        return { data: { encoding: 'base64', content: producer.toString('base64') } };
      } },
    },
  };
  return { github, reads: () => reads };
}

function recoveryGithub(state) {
  const comments = [{
    id: 91,
    body: '<!-- keepalive-loop-summary -->\n' + formatStateComment(state),
    html_url: 'https://example.com/91',
    user: { login: 'agents-workflows-bot[bot]', type: 'Bot' },
  }];
  const actions = [];
  return {
    actions,
    rest: {
      issues: {
        listComments: async () => ({ data: comments }),
        getComment: async ({ comment_id: commentId }) => ({
          data: comments.find((comment) => comment.id === commentId),
        }),
        updateComment: async ({ comment_id: commentId, body }) => {
          comments.find((comment) => comment.id === commentId).body = body;
          actions.push({ type: 'update', commentId, body });
          return { data: { id: commentId } };
        },
        createComment: async ({ body }) => {
          actions.push({ type: 'create', body });
          return { data: { id: 92, html_url: 'https://example.com/92' } };
        },
      },
    },
    paginate: async (fn, params) => (await fn(params)).data,
  };
}

function settleRecovery(recovery) {
  const receiptName = recovery.status === 'released' ? 'released_receipt' : 'recovered_receipt';
  const ownerAttempt = recovery.state[receiptName].owner_attempt;
  const headSha = '1'.repeat(40);
  recovery.state = {
    ...recovery.state,
    status: 'available',
    head_sha: headSha,
    [receiptName]: {
      id: 'receipt-1', owner_attempt: ownerAttempt, claim_digest: '2'.repeat(64),
      head_sha: headSha, provider: 'codex',
    },
  };
  return recovery;
}

function projectCurrentRecovery(recovery) {
  return (input) => projectRecoveredAuthorityState({
    ...input,
    readAuthority: async () => ({ sha: '3'.repeat(40), state: recovery.state }),
    makeRequest: () => 'request',
  });
}

for (const source of sources) {
  test(`${source}: ordinary unassociated dispatch recovers its canonical PR target`, async () => {
    const { github, reads } = setup(source, 'keepalive-dispatch/v2 ordinary pr=1738');
    let lookups = 0;
    const result = await classifyReporterRun({ github, owner: 'stranske', repo: 'repo', run,
      lookupTarget: async () => { lookups += 1; return null; } });
    assert.deepEqual(result, {
      status: 'continue', prNumber: 1738, targetSource: 'ordinary-run-name',
    });
    assert.equal(lookups, 1);
    assert.equal(reads(), 2);
  });

  test(`${source}: the exact Gate extension preserves manual classification`, async () => {
    const prefix = 'run-name: ${{ ';
    const gate = "(github.event_name == 'workflow_run' && format('keepalive-gate/v1 run={0} attempt={1} pr={2}', github.event.workflow_run.id, github.event.workflow_run.run_attempt, github.event.workflow_run.pull_requests[0].number || 'unbound')) || ";
    const extend = (text, expression = gate) => text
      .replace(prefix + gate, prefix)
      .replace(prefix, prefix + expression);
    const lookupTarget = async () => null;
    const original = 'keepalive-dispatch/v2 ordinary pr=1738';
    const approved = setup(source, original, {}, extend);
    assert.deepEqual(await classifyReporterRun({ github: approved.github, owner: 'stranske',
      repo: 'repo', run, lookupTarget }), {
      status: 'continue', prNumber: 1738, targetSource: 'ordinary-run-name',
    });

    const changed = setup(source, original, {}, (text) =>
      extend(text, gate.replace('github.event.workflow_run.id', 'github.run_id')));
    await assert.rejects(classifyReporterRun({ github: changed.github, owner: 'stranske',
      repo: 'repo', run, lookupTarget }), /lacks the dispatch classification contract/);

    const candidate = setup(source, 'keepalive-dispatch/v2 authority-candidate pr=1738', {}, extend);
    await assert.rejects(classifyReporterRun({ github: candidate.github, owner: 'stranske',
      repo: 'repo', run, lookupTarget }), /no immutable attempt index/);

    const automatic = setup(source, original, { event: 'workflow_run' }, extend);
    const result = await classifyReporterRun({ github: automatic.github, owner: 'stranske',
      repo: 'repo', run, lookupTarget });
    assert.equal(result.status, 'skip');
    assert.equal(result.prNumber, undefined);
  });

  test(`${source}: authority candidate without index fails closed`, async () => {
    // Stays a THROW. docs/keepalive/Agents.md: "A missing index for `authority-candidate` ...
    // fails closed for owner follow-up" -- the receipt is left unreconciled and that must
    // escalate, not go quiet. Only the not-our-dispatch case was downgraded in #3839.
    const { github } = setup(source, 'keepalive-dispatch/v2 authority-candidate pr=1738');
    await assert.rejects(classifyReporterRun({ github, owner: 'stranske', repo: 'repo', run,
      lookupTarget: async () => null }), /no immutable attempt index/);
  });

  test(`${source}: malformed or legacy binding cannot become ordinary`, async () => {
    for (const title of [
      '',
      'ordinary',
      'keepalive-dispatch/v1 ordinary',
      'keepalive-dispatch/v2 ordinary',
      'keepalive-dispatch/v2 ordinary pr=0',
      'keepalive-dispatch/v2 ordinary pr=01',
      'keepalive-dispatch/v2 ordinary pr=-1',
      'keepalive-dispatch/v2 ordinary pr=1.5',
      'keepalive-dispatch/v2 ordinary pr=1e3',
      'keepalive-dispatch/v2 ordinary pr= 1738',
      'keepalive-dispatch/v2 ordinary pr=1738 extra',
      'keepalive-dispatch/v2 ordinary pr=9007199254740992',
    ]) {
      const { github } = setup(source, title);
      await assert.rejects(classifyReporterRun({ github, owner: 'stranske', repo: 'repo', run,
        lookupTarget: async () => null }), /canonical versioned PR binding|non-canonical PR binding/);
    }
  });
}

test('verified index wins over an ordinary title and needs no title lookup', async () => {
  const { github, reads } = setup(sources[0], 'keepalive-dispatch/v2 ordinary pr=1738');
  const result = await classifyReporterRun({ github, owner: 'stranske', repo: 'repo', run,
    lookupTarget: async () => ({ prNumber: 42 }) });
  assert.deepEqual(result, { status: 'continue', prNumber: 42 });
  assert.equal(reads(), 0);
});

test('unavailable or corrupt index lookup never becomes an ordinary skip', async () => {
  const { github } = setup(sources[0], 'keepalive-dispatch/v2 ordinary pr=1738');
  await assert.rejects(classifyReporterRun({ github, owner: 'stranske', repo: 'repo', run,
    lookupTarget: async () => { throw new Error('index 503'); } }), /index 503/);
});

test('wrong originating workflow or event cannot claim ordinary routing', async () => {
  for (const override of [{ path: '.github/workflows/other.yml' }, { event: 'push' },
    { run_attempt: 3 }, { head_sha: 'b'.repeat(40) }]) {
    const { github } = setup(sources[0], 'keepalive-dispatch/v2 ordinary pr=1738', override);
    const result = await classifyReporterRun({ github, owner: 'stranske', repo: 'repo', run,
      lookupTarget: async () => null });
    assert.equal(result.status, 'skip');
    assert.match(result.reason, /no verified dispatch classification/);
    assert.equal(result.prNumber, undefined, 'a skip must grant no target');
  }
});

test('originating revision without the classification contract fails closed', async () => {
  const { github } = setup(sources[0], 'keepalive-dispatch/v2 ordinary pr=1738');
  github.rest.repos.getContent = async () => ({ data: {
    encoding: 'base64', content: Buffer.from('name: Agents Keepalive Loop\n').toString('base64'),
  } });
  await assert.rejects(classifyReporterRun({ github, owner: 'stranske', repo: 'repo', run,
    lookupTarget: async () => null }), /lacks the dispatch classification contract/);
});

test('contract-shaped text outside the top-level run-name cannot authorize a target', async () => {
  const { github } = setup(sources[0], 'keepalive-dispatch/v2 ordinary pr=1738');
  const producer = [
    'name: Agents Keepalive Loop',
    'description: |',
    "run-name: ${{ github.event_name == 'workflow_dispatch' && format('keepalive-dispatch/v2 {0} pr={1}', (inputs.authority_challenge_claim != '' || inputs.authority_challenge_fingerprint != '') && 'authority-candidate' || 'ordinary', inputs.pr_number) || 'Agents Keepalive Loop' }}",
  ].join('\n');
  github.rest.repos.getContent = async () => ({ data: {
    encoding: 'base64', content: Buffer.from(producer).toString('base64'),
  } });
  await assert.rejects(classifyReporterRun({ github, owner: 'stranske', repo: 'repo', run,
    lookupTarget: async () => null }), /lacks the dispatch classification contract/);
});

test('associated runs avoid the unassociated locator altogether', async () => {
  const result = await classifyReporterRun({ github: {}, owner: 'stranske', repo: 'repo',
    run: { ...run, pull_requests: [{ number: 42 }] },
    lookupTarget: async () => { throw new Error('unexpected lookup'); } });
  assert.deepEqual(result, { status: 'continue' });
});

for (const status of ['released', 'reopened']) {
  test(`delayed ${status} recovery is located, reconciled, and projected after summary retry`, async () => {
    const previousGeneration = 'b'.repeat(64);
    const nextGeneration = 'c'.repeat(64);
    const ownerAttempt = 'stranske/repo:12345:2';
    const github = recoveryGithub({
      running: false,
      attention: {
        owner: 'automation', disposition: 'automation-retry', generation: '',
        boundary_fingerprint: '', challenge_due_at: null, expires_at: '',
        recovery_generation: previousGeneration, recovery_owner_attempt: ownerAttempt,
      },
    });
    const receiptName = status === 'released' ? 'released_receipt' : 'recovered_receipt';
    const recovery = settleRecovery({
      status,
      previousGeneration,
      state: {
        generation: nextGeneration,
        boundary_fingerprint: 'd'.repeat(64),
        [receiptName]: { owner_attempt: ownerAttempt },
        due_at: '2026-09-30T01:00:00Z',
        expires_at: '2026-09-30T13:00:00Z',
      },
    });
    const context = { repo: { owner: 'stranske', repo: 'repo' } };
    const args = {
      github, context, run, workerEvidence: 'not-started',
      writerLogin: 'agents-workflows-bot[bot]',
      makeRequest: () => 'request',
      lookupTarget: async ({ repository, ownerAttempt: attempt }) => {
        assert.equal(repository, 'stranske/repo');
        assert.equal(attempt, ownerAttempt);
        return { prNumber: 42 };
      },
      reconcileAttempt: async (input) => {
        assert.equal(input.request, 'request');
        assert.equal(input.ownerAttempt, ownerAttempt);
        assert.equal(input.prNumber, 42);
        return recovery;
      },
      projectRecovery: projectCurrentRecovery(recovery),
    };
    const first = await recoverReporterAuthority(args);
    assert.equal(first.status, 'projected');
    assert.equal(first.projection.reason, 'recovered-summary-projected');
    const second = await recoverReporterAuthority(args);
    assert.equal(second.projection.reason, 'already-projected');
    assert.equal(github.actions.filter((action) => action.type === 'update').length, 1);
    const loaded = await loadKeepaliveState({ github, context, prNumber: 42, trace: '' });
    assert.equal(loaded.state.attention.disposition, 'challenge-due');
    assert.equal(loaded.state.attention.generation, nextGeneration);
    assert.equal(loaded.state.attention.recovery_owner_attempt, ownerAttempt);
  });
}

test('404 reconciliation preserves the owner-attempt binding for normal reporting', async () => {
  const missing = new Error('not found');
  missing.status = 404;
  const emptyCommentsGithub = {
    rest: { issues: { listComments: async () => ({ data: [] }) } },
    paginate: async (fn, params) => (await fn(params)).data,
  };
  const result = await recoverReporterAuthority({
    github: emptyCommentsGithub, context: { repo: { owner: 'stranske', repo: 'repo' } }, run,
    workerEvidence: 'started', writerLogin: 'agents-workflows-bot[bot]', prNumber: 42,
    makeRequest: () => 'request',
    reconcileAttempt: async () => { throw missing; },
  });
  assert.equal(result.status, 'continue');
  assert.equal(result.ownerAttempt, 'stranske/repo:12345:2');
});

test('non-released reconciliation preserves the owner-attempt binding for normal reporting', async () => {
  const emptyCommentsGithub = {
    rest: { issues: { listComments: async () => ({ data: [] }) } },
    paginate: async (fn, params) => (await fn(params)).data,
  };
  const result = await recoverReporterAuthority({
    github: emptyCommentsGithub, context: { repo: { owner: 'stranske', repo: 'repo' } }, run,
    workerEvidence: 'started', writerLogin: 'agents-workflows-bot[bot]', prNumber: 42,
    makeRequest: () => 'request',
    reconcileAttempt: async () => ({ status: 'owned' }),
  });
  assert.equal(result.status, 'continue');
  assert.equal(result.ownerAttempt, 'stranske/repo:12345:2');
});

test('non-released delayed reporter stops when a newer attempt owns the running summary', async () => {
  const github = recoveryGithub({
    running: true,
    running_owner_attempt: 'stranske/repo:67890:1',
    attention: { generation: 'a'.repeat(64) },
  });
  const result = await recoverReporterAuthority({
    github, context: { repo: { owner: 'stranske', repo: 'repo' } }, run,
    workerEvidence: 'started', writerLogin: 'agents-workflows-bot[bot]', prNumber: 42,
    makeRequest: () => 'request',
    reconcileAttempt: async () => ({ status: 'owned' }),
  });
  assert.equal(result.status, 'superseded');
  assert.equal(result.projection.reason, 'running-attempt-superseded');
  assert.equal(github.actions.length, 0);
});

test('recovery rejects unknown worker evidence before authority mutation', async () => {
  await assert.rejects(recoverReporterAuthority({
    github: {}, context: { repo: { owner: 'stranske', repo: 'repo' } }, run,
    workerEvidence: 'unknown', writerLogin: 'agents-workflows-bot[bot]',
    makeRequest: () => { throw new Error('must not request'); },
  }), /execution evidence is unknown/);
});

test('recovery rejects a delayed summary marker for a different attempt or generation', async () => {
  const github = recoveryGithub({
    running: false,
    attention: {
      owner: 'automation', disposition: 'automation-retry', generation: '',
      recovery_generation: 'e'.repeat(64),
      recovery_owner_attempt: 'stranske/repo:999:1',
    },
  });
  const recovery = settleRecovery({
    status: 'released', previousGeneration: 'b'.repeat(64), state: {
      generation: 'c'.repeat(64), boundary_fingerprint: 'd'.repeat(64),
      released_receipt: { owner_attempt: 'stranske/repo:12345:2' },
      due_at: '2026-09-30T01:00:00Z', expires_at: '2026-09-30T13:00:00Z',
    },
  });
  await assert.rejects(recoverReporterAuthority({
    github,
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    run,
    workerEvidence: 'not-started',
    writerLogin: 'agents-workflows-bot[bot]',
    makeRequest: () => 'request',
    lookupTarget: async () => ({ prNumber: 42 }),
    reconcileAttempt: async () => recovery,
    projectRecovery: projectCurrentRecovery(recovery),
  }), /does not match the recovered generation/);
  assert.equal(github.actions.length, 0);
});

test('superseded recovery stops reporter processing without comment mutation', async () => {
  const github = recoveryGithub({ running: false, attention: {} });
  const result = await recoverReporterAuthority({
    github, context: { repo: { owner: 'stranske', repo: 'repo' } }, run,
    workerEvidence: 'not-started', writerLogin: 'agents-workflows-bot[bot]', prNumber: 42,
    makeRequest: () => 'request',
    reconcileAttempt: async () => ({ status: 'released', state: {} }),
    projectRecovery: async () => ({ projected: false, reason: 'recovery-superseded' }),
  });
  assert.equal(result.status, 'superseded');
  assert.equal(result.projection.reason, 'recovery-superseded');
  assert.equal(github.actions.length, 0);
});

test('owner attempt parsing is repository-bound and canonical', () => {
  assert.deepEqual(parseOwnerAttempt('stranske/repo', 'STRANSKE/REPO:12345:2'), {
    ownerAttempt: 'stranske/repo:12345:2', runId: 12345, runAttempt: 2,
  });
  assert.equal(parseOwnerAttempt('stranske/repo', 'stranske/other:12345:2'), null);
  assert.equal(parseOwnerAttempt('stranske/repo', 'stranske/repo:0:2'), null);
  assert.equal(parseOwnerAttempt('stranske/repo', 'stranske/repo:12345:0'), null);
  assert.equal(parseOwnerAttempt('stranske/repo', 'stranske/repo:extra:12345:2'), null);
  assert.equal(parseOwnerAttempt('stranske/repo', 'stranske/repo:01:2'), null);
  assert.equal(parseOwnerAttempt('stranske/repo', 'stranske/repo:9007199254740992:2'), null);
});

test('a later replay wake recovers a dropped middle reporter from the current receipt', async () => {
  const ownerAttempt = 'stranske/repo:222:3';
  const receipt = { owner_attempt: ownerAttempt, head_sha: head };
  const reconciliations = [];
  const projections = [];
  const github = {
    request: async (route, params) => {
      assert.equal(route,
        'GET /repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{attempt_number}');
      assert.equal(params.run_id, 222);
      assert.equal(params.attempt_number, 3);
      return { data: { id: 222, run_attempt: 3, head_sha: head, status: 'completed' } };
    },
  };
  const result = await replayReporterAuthority({
    github,
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    prNumber: 42,
    writerLogin: 'agents-workflows-bot[bot]',
    readAuthority: async () => ({ state: { receipt } }),
    lookupTarget: async ({ ownerAttempt: actual }) => {
      assert.equal(actual, ownerAttempt);
      return { prNumber: 42, state: { receipt } };
    },
    workerEvidenceForAttempt: async () => 'not-started',
    reconcileAttempt: async (input) => {
      reconciliations.push(input);
      return { status: 'released', state: { released_receipt: receipt } };
    },
    projectRecovery: async (input) => {
      projections.push(input);
      return { projected: true };
    },
    makeRequest: () => 'request',
  });
  assert.equal(reconciliations.length, 1);
  assert.equal(reconciliations[0].ownerAttempt, ownerAttempt);
  assert.equal(reconciliations[0].workerEvidence, 'not-started');
  assert.equal(projections.length, 1);
  assert.equal(result.results[0].status, 'released');
});

test('replay is a no-op when an ordinary PR has no authority ledger', async () => {
  const result = await replayReporterAuthority({
    github: { request: async () => { throw new Error('no run lookup expected'); } },
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    prNumber: 42,
    readAuthority: async (_request, repository, number) => {
      assert.equal(repository, 'stranske/repo');
      assert.equal(number, 42);
      return null;
    },
    hasAttemptIndexes: async (_request, repository, number) => {
      assert.equal(repository, 'stranske/repo');
      assert.equal(number, 42);
      return false;
    },
    makeRequest: () => 'request',
  });
  assert.deepEqual(result, { prNumber: 42, results: [] });
});

test('replay still fails closed when an authority ledger read fails', async () => {
  await assert.rejects(replayReporterAuthority({
    github: {},
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    prNumber: 42,
    readAuthority: async () => { throw new Error('ledger unavailable'); },
    makeRequest: () => 'request',
  }), /ledger unavailable/);
});

test('replay fails closed when an authority candidate PR has a missing ledger but has attempt indexes', async () => {
  await assert.rejects(replayReporterAuthority({
    github: { request: async () => { throw new Error('no run lookup expected'); } },
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    prNumber: 42,
    readAuthority: async (_request, repository, number) => {
      assert.equal(repository, 'stranske/repo');
      assert.equal(number, 42);
      return null;
    },
    hasAttemptIndexes: async (_request, repository, number) => {
      assert.equal(repository, 'stranske/repo');
      assert.equal(number, 42);
      return true;  // PR has attempt indexes, so it's an authority candidate
    },
    makeRequest: () => 'request',
  }), /Authority ledger is missing for a PR with attempt indexes/);
});

test('replay rejects a present receipt with an invalid owner attempt', async () => {
  await assert.rejects(replayReporterAuthority({
    github: {},
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    prNumber: 42,
    readAuthority: async () => ({ state: {
      released_receipt: { owner_attempt: 'stranske/other:222:3' },
    } }),
    makeRequest: () => 'request',
  }), /invalid owner attempt/);
});

test('replay fails closed when reconciliation remains uncertain', async () => {
  const ownerAttempt = 'stranske/repo:222:3';
  const receipt = { owner_attempt: ownerAttempt, head_sha: head };
  let projections = 0;
  await assert.rejects(replayReporterAuthority({
    github: { request: async () => ({
      data: { id: 222, run_attempt: 3, head_sha: head, status: 'completed' },
    }) },
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    prNumber: 42,
    writerLogin: 'agents-workflows-bot[bot]',
    readAuthority: async () => ({ state: { receipt } }),
    lookupTarget: async () => ({ prNumber: 42, state: { receipt } }),
    workerEvidenceForAttempt: async () => 'not-started',
    reconcileAttempt: async () => ({ status: 'uncertain', reason: 'write-uncertain' }),
    projectRecovery: async () => { projections += 1; },
    makeRequest: () => 'request',
  }), /reconciliation is uncertain.*write-uncertain/);
  assert.equal(projections, 0);
});

test('replay fails closed when exact-attempt worker evidence is unknown', async () => {
  const ownerAttempt = 'stranske/repo:222:3';
  const receipt = { owner_attempt: ownerAttempt, head_sha: head };
  await assert.rejects(replayReporterAuthority({
    github: { request: async () => ({
      data: { id: 222, run_attempt: 3, head_sha: head, status: 'completed' },
    }) },
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    prNumber: 42,
    writerLogin: 'agents-workflows-bot[bot]',
    readAuthority: async () => ({ state: { receipt } }),
    lookupTarget: async () => ({ prNumber: 42, state: { receipt } }),
    workerEvidenceForAttempt: async () => 'unknown',
    reconcileAttempt: async () => { throw new Error('must not reconcile'); },
    makeRequest: () => 'request',
  }), /worker evidence is unknown/);
});

test('replay defers an exact active attempt without worker reads or state writes', async () => {
  const ownerAttempt = 'stranske/repo:222:3';
  const receipt = { owner_attempt: ownerAttempt, head_sha: head };
  let workerReads = 0;
  let reconciliations = 0;
  let projections = 0;
  const result = await replayReporterAuthority({
    github: { request: async () => ({
      data: { id: 222, run_attempt: 3, head_sha: head, status: 'in_progress' },
    }) },
    context: { repo: { owner: 'stranske', repo: 'repo' } },
    prNumber: 42,
    writerLogin: 'agents-workflows-bot[bot]',
    readAuthority: async () => ({ state: { receipt } }),
    lookupTarget: async () => ({ prNumber: 42, state: { receipt } }),
    workerEvidenceForAttempt: async () => { workerReads += 1; },
    reconcileAttempt: async () => { reconciliations += 1; },
    projectRecovery: async () => { projections += 1; },
    makeRequest: () => 'request',
  });
  assert.deepEqual(result, { prNumber: 42, results: [{
    ownerAttempt,
    workerEvidence: null,
    status: 'deferred-active-attempt',
    projection: null,
  }] });
  assert.equal(workerReads, 0);
  assert.equal(reconciliations, 0);
  assert.equal(projections, 0);
});
