const assert = require('node:assert/strict');
const childProcess = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const { resolveTargets, runExactDependencyContract } = require('../dependency-repair-pr-route.js');

function routeFixture(pull, run, attempt, workflow) {
  const context = {
    eventName: 'workflow_run',
    ref: 'refs/heads/main',
    payload: {
      repository: pull.base.repo,
      workflow,
      workflow_run: structuredClone(run),
    },
  };
  return {
    context,
    getRun: async () => run,
    getAttempt: async () => attempt,
    getWorkflow: async () => workflow,
    loadPull: async () => pull,
    listPullsForCommit: async () => [pull],
  };
}

function sampleRoute() {
  const repository = { id: 41, default_branch: 'main' };
  const head = { repo: repository, ref: 'renovate/example', sha: 'a'.repeat(40) };
  const base = { repo: repository, ref: 'main' };
  const pr = {
    number: 46, state: 'open', head, base, user: { login: 'renovate[bot]' },
  };
  const workflow = { id: 19, name: 'Gate', path: '.github/workflows/pr-00-gate.yml' };
  const run = {
    id: 7, run_attempt: 1, status: 'completed', event: 'pull_request',
    workflow_id: workflow.id, path: workflow.path, repository,
    head_repository: repository, head_sha: head.sha, head_branch: head.ref,
    pull_requests: [{ number: pr.number, base, head }],
  };
  return { pr, opts: routeFixture(pr, run, structuredClone(run), workflow) };
}

test('Gate completion binds its PR and live head and refuses invalid run identity', async () => {
  const { pr, opts } = sampleRoute();
  assert.deepEqual(await resolveTargets(opts), [{ number: pr.number, head: pr.head.sha }]);
  const attempt = await opts.getAttempt();
  await assert.rejects(resolveTargets({
    ...opts,
    getAttempt: async () => ({ ...attempt, pull_requests: [] }),
  }), /exactly one pull request/);
  await assert.rejects(resolveTargets({
    ...opts,
    getAttempt: async () => ({ ...attempt, run_attempt: 2 }),
  }), /attempt or exact head is unavailable/);
});

test('empty native associations skip only after a successful empty open-PR lookup', async () => {
  const { pr, opts } = sampleRoute();
  const emptyGate = { ...await opts.getRun(), pull_requests: [] };
  const request = routeFixture(pr, emptyGate, structuredClone(emptyGate), opts.context.payload.workflow);
  const ok = { status: 200, data: [], headers: {} };
  const lookups = [];
  const unexpectedLoad = async () => assert.fail('an unassociated Gate must not load a PR');
  assert.deepEqual(await resolveTargets({
    ...request,
    loadPull: unexpectedLoad,
    listOpenPullsByHead: async (head, base) => { lookups.push({ head, base }); return ok; },
  }), []);
  assert.deepEqual(lookups, [{ head: pr.head.ref, base: pr.base.ref }]);

  for (const response of [
    { ...ok, data: [pr] },
    { ...ok, data: {} },
    { ...ok, status: 304 },
    { ...ok, headers: { link: 'next page' } },
  ]) {
    await assert.rejects(resolveTargets({
      ...request, loadPull: unexpectedLoad, listOpenPullsByHead: async () => response,
    }), /exact open-PR lookup/);
  }
  await assert.rejects(resolveTargets({
    ...request,
    listOpenPullsByHead: async () => { throw new Error('GitHub API unavailable'); },
  }), /GitHub API unavailable/);
});

test('missing, mixed or inconsistent Gate evidence stops before the branch lookup', async () => {
  const { pr, opts } = sampleRoute();
  const original = await opts.getRun();
  const emptyGate = { ...original, pull_requests: [] };
  const request = routeFixture(pr, emptyGate, structuredClone(emptyGate), opts.context.payload.workflow);
  const listOpenPullsByHead = async () => assert.fail('invalid evidence must not trigger a lookup');
  for (const attempt of [
    { ...emptyGate, pull_requests: undefined },
    original,
    { ...original, pull_requests: [...original.pull_requests, ...original.pull_requests] },
  ]) {
    await assert.rejects(resolveTargets({ ...request, getAttempt: async () => attempt, listOpenPullsByHead }),
      /exactly one pull request/);
  }
  await assert.rejects(resolveTargets({
    ...request, getAttempt: async () => ({ ...emptyGate, run_attempt: 2 }), listOpenPullsByHead,
  }), /attempt or exact head is unavailable/);
});

test('a Gate whose PR finished between the event and the API reads ends without error', async () => {
  const { pr, opts } = sampleRoute();
  const run = await opts.getRun();
  const lostAssociation = async () => ({ ...run, pull_requests: [] });
  const logs = [];
  const merged = { ...pr, state: 'closed', merged_at: '2026-12-25T00:00:00Z' };
  const closed = { ...pr, number: pr.number + 1, state: 'closed' };
  const finished = (pulls) => ({
    ...opts, getAttempt: lostAssociation,
    listPullsForCommit: async head => {
      assert.equal(head, run.head_sha);
      return pulls;
    },
    log: (line) => logs.push(line),
  });
  assert.deepEqual(await resolveTargets(finished([merged, closed])), []);
  assert.match(logs[0], /merged or closed/);
  for (const pulls of [[pr], [merged, { ...closed, state: 'open' }], [closed], []]) {
    await assert.rejects(resolveTargets(finished(pulls)), /exactly one pull request/);
  }
  await assert.rejects(resolveTargets({
    ...finished([merged]),
    getRun: async () => ({ ...run, pull_requests: [{ ...run.pull_requests[0], number: closed.number }] }),
    listPullsForCommit: async () => assert.fail('conflicting PR numbers must stop before commit lookup'),
  }), /exactly one pull request/);
  // Evidence that names a different head never counts as a finished PR.
  const otherHead = { ...run, pull_requests: [{ ...run.pull_requests[0],
    head: { ...pr.head, sha: 'c'.repeat(40) } }] };
  await assert.rejects(resolveTargets({
    ...finished([merged]), getRun: async () => ({ ...run, pull_requests: [] }), getAttempt: async () => otherHead,
    context: { ...opts.context, payload: { ...opts.context.payload,
      workflow_run: { ...opts.context.payload.workflow_run, pull_requests: [] } } },
  }), /exactly one pull request/);
});

test('an ordinary superseded Gate produces no target when the live PR confirms the updated association', async () => {
  const { pr, opts } = sampleRoute();
  const olderPr = { ...pr, head: { ...pr.head, ref: 'docs/example' }, user: { login: 'maintainer' } };
  const current = { ...olderPr, head: { ...olderPr.head, sha: 'b'.repeat(40) } };
  const run = {
    ...await opts.getRun(),
    head_branch: olderPr.head.ref,
    pull_requests: [{ ...olderPr, head: current.head }],
  };
  const event = { ...run, pull_requests: [olderPr] };
  const request = routeFixture(current, run, structuredClone(run), opts.context.payload.workflow);
  request.context.payload.workflow_run = event;
  assert.deepEqual(await resolveTargets(request), []);
  const closed = { ...olderPr, state: 'closed' };
  assert.deepEqual(await resolveTargets(routeFixture(closed, event, event, opts.context.payload.workflow)), []);
  await assert.rejects(resolveTargets({
    ...request, loadPull: async () => ({ ...current, number: current.number + 1 }),
  }), /association head matches neither/);
});

test('a superseded eligible Gate never selects the newer head and still needs matching native evidence', async () => {
  const { pr, opts } = sampleRoute();
  const current = {
    ...pr,
    head: { ...pr.head, sha: 'b'.repeat(40) },
    body: '<!-- dependency-repair-promotion:v1 {} -->',
    labels: [{ name: 'dependency:repair-promotion' }, { name: 'workflow:source-dependabot' }],
  };
  const request = { ...opts, loadPull: async () => current };
  assert.deepEqual(await resolveTargets(request), []);

  const run = await opts.getRun();
  const unexplained = { ...run.pull_requests[0], head: { ...pr.head, sha: 'c'.repeat(40) } };
  await assert.rejects(resolveTargets({
    ...request, getRun: async () => ({ ...run, pull_requests: [unexplained] }),
  }), /association head matches neither/);
  await assert.rejects(resolveTargets({
    ...request, getAttempt: async () => ({ ...run, pull_requests: [run.pull_requests[0], unexplained] }),
  }), /exactly one pull request/);
});

test('manual dispatch binds both inputs on the default branch', async () => {
  const { pr, opts } = sampleRoute();
  const context = { ...opts.context, eventName: 'workflow_dispatch' };
  const manual = { number: String(pr.number), head: pr.head.sha };
  assert.deepEqual(await resolveTargets({ ...opts, context, manual }), [{ number: pr.number, head: pr.head.sha }]);
  await assert.rejects(resolveTargets({
    ...opts, context, manual: { ...manual, head: '' },
  }), /full lowercase SHA/);
  await assert.rejects(resolveTargets({
    ...opts, context: { ...context, ref: 'refs/heads/topic' }, manual,
  }), /default branch/);
  await assert.rejects(resolveTargets({
    ...opts, context, manual,
    loadPull: async () => ({ ...pr, head: { ...pr.head, sha: 'b'.repeat(40) } }),
  }), /exact head does not match/);
});

test('two adjacent reconciliation windows select a native routing-label removal once and skip ordinary PRs', async () => {
  const { pr, opts } = sampleRoute();
  const context = {
    ...opts.context, eventName: 'schedule', runId: 20, sha: 'b'.repeat(40),
  };
  const promotion = {
    ...pr, number: 47, head: { ...pr.head, ref: 'agent/deps-repair-example' },
    user: { login: 'maintainer' }, body: '<!-- dependency-repair-promotion:v1 {} -->',
    updated_at: '2026-12-03T10:20:00Z',
  };
  const routine = { ...pr, updated_at: '2026-12-03T11:32:00Z' };
  const nativeRun = {
    id: context.runId, event: 'schedule', path: '.github/workflows/pr-46-dependency-repair-contract.yml',
    repository: context.payload.repository, head_branch: 'main', head_sha: context.sha,
  };
  const timelineRequests = [];
  const listTimeline = async function* (number) {
    timelineRequests.push(number);
    yield [
      { event: 'commented', created_at: '2026-12-03T10:19:00Z' },
      { event: 'labeled', label: { name: 'other' }, created_at: '2026-12-03T10:19:30Z' },
      { event: 'unlabeled', label: { name: 'workflow_source_dependabot' }, created_at: promotion.updated_at },
    ];
  };
  const listPulls = async function* () { yield [routine, promotion]; };
  const reconcile = created_at => resolveTargets({
    ...opts, context, getRun: async () => ({ ...nativeRun, created_at }), listPulls, listTimeline,
  });
  assert.deepEqual(await reconcile('2026-12-03T11:22:00Z'), [
    { number: promotion.number, head: promotion.head.sha },
  ]);
  assert.deepEqual(await reconcile('2026-12-03T12:24:00Z'), []);
  assert.deepEqual(timelineRequests, [promotion.number]);
});

test('non-default Gate and unsupported fork skip before any authoritative follow-up reads', async () => {
  const { opts } = sampleRoute();
  const noRead = async () => { throw new Error('unexpected read'); };
  opts.context.payload.workflow_run.pull_requests[0].base.ref = 'release';
  assert.deepEqual(await resolveTargets({ ...opts, getRun: noRead, loadPull: noRead }), []);
  opts.context.payload.workflow_run.head_repository = { id: 12 };
  assert.deepEqual(await resolveTargets({ ...opts, getRun: noRead, loadPull: noRead }), []);
});

test('an ordinary unrelated PR needs no public Actions metadata reads', async () => {
  const { pr, opts } = sampleRoute();
  const unrelated = { ...pr, head: { ...pr.head, ref: 'docs/example' }, user: { login: 'maintainer' } };
  const noActionRead = async () => { throw new Error('unexpected Actions metadata request'); };
  assert.deepEqual(await resolveTargets({
    ...opts, loadPull: async () => unrelated,
    getRun: noActionRead, getAttempt: noActionRead, getWorkflow: noActionRead,
  }), []);
});

async function runStep({ pr, commits, loadPull = async () => pr, fixtureGit, expectedFilter = 'tree:0' }) {
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'pr46-replay-'));
  try {
    const repository = pr.base.repo.full_name;
    const context = {
      eventName: 'workflow_run', payload: { repository: pr.base.repo },
      ref: `refs/heads/${pr.base.repo.default_branch}`, runId: 1,
      repo: { owner: repository.split('/')[0], repo: repository.split('/')[1] },
    };
    const outputs = {};
    const failures = [];
    let summary = '';
    const core = {
      setOutput: (key, value) => { outputs[key] = JSON.parse(value); },
      info: () => {},
      setFailed: message => failures.push(message),
      summary: {
        addHeading() { return this; },
        addRaw() { return this; },
        addCodeBlock(value) { summary = JSON.parse(value); return this; },
        async write() {},
      },
    };
    const github = {
      rest: {
        pulls: { get: async () => ({ data: await loadPull() }), listCommits: () => {} },
        repos: { getCommit: async () => { throw new Error('unexpected commit detail lookup'); } },
      },
      paginate: async () => commits,
    };
    const execFile = (binary, args, options) => {
      assert.equal(binary, 'git');
      if (args[2] === 'rev-parse' && args[3] === 'HEAD') return 'a'.repeat(40);
      if (args[2] === 'remote' && args[3] === 'add') {
        assert.equal(args[5], `https://github.com/${repository}.git`);
        const local = fixtureGit;
        return childProcess.execFileSync(binary, [...args.slice(0, 5), local], options);
      }
      if (args[2] === 'fetch') {
        assert.deepEqual(args.slice(3), [
          '--no-tags', '--quiet', '--depth=1', `--filter=${expectedFilter}`, 'origin',
          `+refs/pull/${pr.number}/head:refs/remotes/pull/${pr.number}`,
        ]);
        const refspec = `+refs/heads/candidate:refs/remotes/pull/${pr.number}`;
        return childProcess.execFileSync(binary, [...args.slice(0, -1), '--update-shallow', refspec], options);
      }
      return childProcess.execFileSync(binary, args, options);
    };
    await runExactDependencyContract({
      context, github, core, execFile,
      env: {
        PR_NUMBER: String(pr.number), EXPECTED_HEAD: pr.head.sha,
        GITHUB_WORKSPACE: scratch, RUNNER_TEMP: scratch, GITHUB_SERVER_URL: 'https://github.com',
        GITHUB_REPOSITORY: repository, GITHUB_RUN_ATTEMPT: '1', GITHUB_WORKFLOW_SHA: 'a'.repeat(40),
      },
    });
    assert.deepEqual(summary, outputs.provenance);
    return { receipt: outputs.provenance, failures };
  } finally {
    fs.rmSync(scratch, { recursive: true, force: true });
  }
}

test('the exact ordinary PR produces a receipt and a later head change fails closed', async t => {
  const gitRepo = fs.mkdtempSync(path.join(os.tmpdir(), 'pr46-subject-'));
  t.after(() => fs.rmSync(gitRepo, { recursive: true, force: true }));
  const git = (...args) => childProcess.execFileSync('git', ['-C', gitRepo, ...args], { encoding: 'utf8' }).trim();
  git('init', '-q', '-b', 'candidate');
  git('-c', 'user.name=Test Bot', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-qm', 'Update lockfile');
  const sha = git('rev-parse', 'HEAD');
  const { pr } = sampleRoute();
  pr.head.sha = sha;
  pr.base.repo.full_name = 'stranske/Workflows';
  pr.head.repo.full_name = pr.base.repo.full_name;
  pr.commits = 1;
  pr.labels = [];
  pr.body = '';
  const commits = [{ sha, author: { login: 'renovate[bot]' }, commit: { message: 'Update lockfile' } }];
  let attempts = 0;
  const good = await runStep({
    pr, commits, fixtureGit: gitRepo,
    loadPull: async () => {
      if (++attempts === 1) {
        throw Object.assign(new Error('temporary GitHub API failure'), {
          status: 503,
          request: { method: 'GET' },
        });
      }
      return pr;
    },
  });
  assert.equal(good.receipt.status, 'passed');
  assert.equal(good.receipt.head, sha);
  assert.deepEqual(good.failures, []);
  assert.equal(attempts, 4);

  let reads = 0;
  const moved = await runStep({
    pr, commits, fixtureGit: gitRepo,
    loadPull: async () => (++reads < 3 ? pr : { ...pr, head: { ...pr.head, sha: 'b'.repeat(40) } }),
  });
  assert.equal(moved.receipt.status, 'rejected');
  assert.ok(moved.failures.length);
});

test('an unparseable promotion marker fails before fetching Git data', async () => {
  const { pr } = sampleRoute();
  pr.base.repo.full_name = 'stranske/Workflows';
  pr.body = '<!-- dependency-repair-promotion:v1 not-json -->';
  const result = await runStep({ pr, commits: [] });
  assert.equal(result.receipt.status, 'rejected');
  assert.match(result.failures.join(' '), /malformed/);
});
