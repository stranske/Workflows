const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const {
  discoverWorkflowRuns,
  collectBlockerData,
  collectBlockerFacts,
  prepareGateBlockerPublish,
  upsertGateBlockerComment,
  propagateGateCommitStatus,
  resolveAutofixContext,
  inspectFailingJobs,
  evaluateAutofixRerunGuard,
  ensureAutofixComment,
  updateFailureTracker,
  resolveFailureIssuesForRecoveredPR,
  autoHealFailureIssues,
  snapshotFailureIssues,
  applyCiFailureLabel,
  removeCiFailureLabel,
  trackedGateContext,
} = require('../maint-post-ci');

function createCore() {
  const outputs = {};
  const summary = {
    items: [],
    addHeading(text) {
      this.items.push(['heading', text]);
      return this;
    },
    addRaw(text) {
      this.items.push(['raw', text]);
      return this;
    },
    async write() {
      return undefined;
    },
  };
  return {
    outputs,
    summary,
    setOutput(key, value) {
      outputs[key] = value;
    },
    notice() {},
    info() {},
    warning() {},
  };
}

test('discoverWorkflowRuns collects gate run metadata', async () => {
  const core = createCore();
  const context = {
    repo: { owner: 'octo', repo: 'demo' },
    payload: {
      workflow_run: {
        head_sha: 'abc123',
        pull_requests: [{ head: { sha: 'abc123' } }],
      },
    },
    sha: 'abc123',
  };
  const jobList = [{ name: 'job', conclusion: 'success', status: 'completed', html_url: 'job-url' }];
  const github = {
    rest: {
      actions: {
        listWorkflowRuns: async () => ({
          data: {
            workflow_runs: [
              { id: 42, head_sha: 'abc123', run_attempt: 1, conclusion: 'success', status: 'completed', html_url: 'run-url' },
            ],
          },
        }),
        listJobsForWorkflowRun: async () => jobList,
      },
    },
    paginate: async (fn, params) => {
      assert.equal(fn, github.rest.actions.listJobsForWorkflowRun);
      assert.equal(params.run_id, 42);
      return jobList;
    },
  };
  delete process.env.WORKFLOW_TARGETS_JSON;
  await discoverWorkflowRuns({ github, context, core });
  assert.equal(core.outputs.head_sha, 'abc123');
  assert.equal(core.outputs.ci_run_id, '42');
  const collected = JSON.parse(core.outputs.runs);
  assert.equal(collected.length, 1);
  assert.equal(collected[0].jobs.length, 1);
});

test('collectBlockerData attaches failed-job logs, statuses, checks and mergeable state', async () => {
  const core = createCore();
  const logsDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gate-job-logs-'));
  const workflowRun = {
    id: 77, run_attempt: 1, head_sha: 'abc123', status: 'completed', conclusion: 'failure',
    html_url: 'run-url', pull_requests: [{ number: 6140, head: { sha: 'abc123' } }],
  };
  const context = {
    eventName: 'workflow_run', repo: { owner: 'octo', repo: 'demo' },
    payload: { workflow_run: workflowRun },
  };
  const jobList = [
    { id: 11, name: 'Python CI / python 3.13', conclusion: 'failure', status: 'completed' },
    { id: 12, name: 'Docs guard', conclusion: 'success', status: 'completed' },
  ];
  const downloaded = [];
  const github = {
    rest: {
      actions: {
        listJobsForWorkflowRunAttempt: () => {},
        downloadJobLogsForWorkflowRun: async ({ job_id }) => {
          downloaded.push(job_id);
          return { data: '2026-12-25T06:48:01.8Z error: No solution found when resolving dependencies\n' };
        },
      },
      repos: {
        getCombinedStatusForRef: async ({ ref }) => {
          assert.equal(ref, 'abc123');
          return { data: { statuses: [{ context: 'ci/x', state: 'pending', description: 'waiting' }] } };
        },
      },
      checks: { listForRef: () => {} },
      pulls: {
        get: async ({ pull_number }) => {
          assert.equal(pull_number, 6140);
          return { data: { mergeable: false, mergeable_state: 'dirty', base: { ref: 'main' } } };
        },
      },
    },
    paginate: async (fn) => {
      if (fn === github.rest.checks.listForRef) {
        return [
          { id: 11, name: 'Python CI / python 3.13', status: 'completed', conclusion: 'failure' },
          {
            id: 99,
            name: 'CodeRabbit',
            status: 'queued',
            conclusion: null,
            output: { title: '', summary: '\nReviewing pull request\nDetails' },
          },
        ];
      }
      return jobList;
    },
  };
  delete process.env.WORKFLOW_TARGETS_JSON;
  process.env.GATE_JOB_LOGS_DIR = logsDir;
  try {
    await discoverWorkflowRuns({ github, context, core });
    const collected = JSON.parse(core.outputs.runs);
    await collectBlockerData({
      github,
      owner: 'octo',
      repo: 'demo',
      headSha: 'abc123',
      prNumber: 6140,
      collected,
      core,
      logsDir,
    });
    core.setOutput('runs', JSON.stringify(collected));
  } finally {
    delete process.env.GATE_JOB_LOGS_DIR;
  }
  assert.deepEqual(downloaded, [11]);
  const runs = JSON.parse(core.outputs.runs);
  const failed = runs[0].jobs.find(job => job.id === 11);
  assert.match(fs.readFileSync(failed.log_file, 'utf8'), /No solution found/);
  assert.equal(runs[0].jobs.find(job => job.id === 12).log_file, undefined);
  assert.deepEqual(JSON.parse(core.outputs.statuses), [
    { context: 'ci/x', state: 'pending', description: 'waiting', target_url: '' },
  ]);
  const checks = JSON.parse(core.outputs.checks);
  assert.deepEqual(checks.map(check => check.name), ['CodeRabbit']);
  assert.equal(checks[0].summary, 'Reviewing pull request');
  assert.deepEqual(JSON.parse(core.outputs.mergeable), {
    mergeable: false, mergeable_state: 'dirty', base_ref: 'main',
  });
  assert.equal(core.outputs.pr_number, '6140');
});

test('discoverWorkflowRuns drops the running summary job from the inline Gate', async () => {
  const core = createCore();
  const context = {
    eventName: 'pull_request', repo: { owner: 'octo', repo: 'demo' }, runId: 5, sha: 'merge',
    payload: { pull_request: { number: 7, head: { sha: 'abc123' } } },
  };
  const jobList = [
    { id: 1, name: 'python-ci', conclusion: 'failure', status: 'completed' },
    { id: 2, name: 'summary', conclusion: null, status: 'in_progress' },
  ];
  const github = {
    rest: {
      actions: {
        getWorkflowRunAttempt: async () => ({ data: { id: 5, run_attempt: 1, head_sha: 'abc123' } }),
        listJobsForWorkflowRunAttempt: () => {},
      },
    },
    paginate: async () => jobList,
  };
  delete process.env.WORKFLOW_TARGETS_JSON;
  process.env.GATE_SELF_JOB_NAME = 'summary';
  process.env.GITHUB_RUN_ATTEMPT = '1';
  try {
    await discoverWorkflowRuns({ github, context, core });
  } finally {
    delete process.env.GATE_SELF_JOB_NAME;
    delete process.env.GITHUB_RUN_ATTEMPT;
  }
  const runs = JSON.parse(core.outputs.runs);
  assert.deepEqual(runs[0].jobs.map(job => job.name), ['python-ci']);
  assert.equal(core.outputs.pr_number, '7');
  assert.equal(core.outputs.statuses, undefined);
});

test('collectBlockerData drops the running summary job from check runs', async () => {
  const core = createCore();
  const context = {
    eventName: 'pull_request', repo: { owner: 'octo', repo: 'demo' }, runId: 5, sha: 'merge',
    payload: { pull_request: { number: 7, head: { sha: 'abc123' } } },
  };
  const jobList = [
    { id: 1, name: 'python-ci', conclusion: 'success', status: 'completed' },
    { id: 2, name: 'summary', conclusion: null, status: 'in_progress' },
  ];
  const github = {
    rest: {
      actions: {
        getWorkflowRunAttempt: async () => ({ data: { id: 5, run_attempt: 1, head_sha: 'abc123' } }),
        listJobsForWorkflowRunAttempt: () => {},
      },
      repos: {
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
      },
      checks: { listForRef: () => {} },
      pulls: {
        get: async () => ({ data: { mergeable: true, mergeable_state: 'clean', base: { ref: 'main' } } }),
      },
    },
    paginate: async (fn) => {
      if (fn === github.rest.checks.listForRef) {
        return [
          { id: 1, name: 'python-ci', status: 'completed', conclusion: 'success' },
          { id: 2, name: 'summary', status: 'in_progress', conclusion: null },
          { id: 3, name: 'CodeRabbit', status: 'completed', conclusion: 'success' },
        ];
      }
      return jobList;
    },
  };
  delete process.env.WORKFLOW_TARGETS_JSON;
  process.env.GATE_SELF_JOB_NAME = 'summary';
  process.env.GITHUB_RUN_ATTEMPT = '1';
  try {
    await discoverWorkflowRuns({ github, context, core });
    const collected = JSON.parse(core.outputs.runs);
    await collectBlockerData({
      github,
      owner: 'octo',
      repo: 'demo',
      headSha: 'abc123',
      prNumber: 7,
      collected,
      core,
      logsDir: fs.mkdtempSync(path.join(os.tmpdir(), 'gate-job-logs-')),
      selfJobName: 'summary',
      excludedJobIds: new Set([2]),
    });
  } finally {
    delete process.env.GATE_SELF_JOB_NAME;
    delete process.env.GITHUB_RUN_ATTEMPT;
  }
  const runs = JSON.parse(core.outputs.runs);
  assert.deepEqual(runs[0].jobs.map(job => job.name), ['python-ci']);
  assert.deepEqual(JSON.parse(core.outputs.checks).map(check => check.name), ['CodeRabbit']);
});

test('Maint 46 binds status and jobs to the originating Gate of Workflows #5126', async () => {
  const oldHead = '4e3a046492663a9895a9f38f3ce73416b60d06eb';
  const authoredHead = 'c0b4b16ee1663308c976910c4fa3ab3a5c806a7b';
  const baseHead = '52ac5bc9b87f088528e35cf9e8296b922a27a416';
  const evaluatedMerge = '1b98b4649fa79f4afb5d075693a05c859997f0f1';
  const cases = [
    { runId: 45558432257, evaluated: oldHead, parents: ['2f4a30e1fa68572c6b60fac88c66a100549360eb', baseHead], target: '' },
    { runId: 45558988349, evaluated: authoredHead, target: authoredHead },
    { runId: 45558988349, evaluated: evaluatedMerge, parents: [baseHead, authoredHead], target: authoredHead },
    { runId: 45558988349, evaluated: evaluatedMerge, parents: [authoredHead, baseHead], target: '' },
  ];
  for (const { runId, evaluated, parents, target } of cases) {
    const core = createCore();
    const workflowRun = {
      id: runId, run_attempt: 1, head_sha: evaluated, status: 'completed',
      conclusion: 'cancelled', html_url: `https://github.com/stranske/Workflows/actions/runs/${runId}`,
      pull_requests: [{ number: 5126, head: { sha: authoredHead }, base: { sha: baseHead } }],
    };
    const context = {
      eventName: 'workflow_run', repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { workflow_run: workflowRun },
    };
    const jobsLookups = [];
    const listJobsForWorkflowRunAttempt = () => {};
    const github = {
      rest: {
        actions: {
          listJobsForWorkflowRunAttempt,
          listWorkflowRuns: async () => ({ data: { workflow_runs: [{
            id: 45558988349, head_sha: authoredHead, status: 'queued',
          }] } }),
        },
        repos: { getCommit: async ({ ref }) => {
          assert.equal(ref, evaluated);
          assert.ok(parents);
          return { data: { sha: evaluated, parents: parents.map(sha => ({ sha })) } };
        } },
      },
      paginate: async (method, params) => {
        jobsLookups.push({ ...params, expectedMethod: method === listJobsForWorkflowRunAttempt });
        return [];
      },
    };
    await discoverWorkflowRuns({ github, context, core });
    assert.equal(core.outputs.head_sha, target, `attribution of Gate ${runId} evaluated at ${evaluated}`);
    assert.equal(core.outputs.gate_run_id, target ? String(runId) : '');
    assert.deepEqual(jobsLookups, target ? [
      { owner: 'stranske', repo: 'Workflows', run_id: runId, per_page: 100, attempt_number: 1, expectedMethod: true },
    ] : []);
  }
});

test('propagateGateCommitStatus posts commit status', async () => {
  const core = createCore();
  const context = { repo: { owner: 'octo', repo: 'demo' }, payload: { workflow_run: { id: 77 } } };
  let called = null;
  const github = {
    rest: {
      repos: {
        createCommitStatus: async payload => {
          called = payload;
        },
      },
    },
  };
  process.env.HEAD_SHA = 'abc123';
  process.env.RUN_CONCLUSION = 'success';
  process.env.RUN_STATUS = 'completed';
  process.env.GATE_RUN_URL = 'https://example/run';
  await propagateGateCommitStatus({ github, context, core });
  assert.deepEqual(called, {
    owner: 'octo',
    repo: 'demo',
    sha: 'abc123',
    state: 'success',
    context: 'Gate / gate',
    description: 'Gate workflow succeeded.',
    target_url: 'https://example/run',
  });
});

test('resolveAutofixContext identifies PR and eligible files', async () => {
  const core = createCore();
  const context = {
    repo: { owner: 'octo', repo: 'demo' },
    payload: {
      workflow_run: {
        pull_requests: [{ number: 15, head: { ref: 'feature', sha: 'abc123' }, draft: false }],
        head_branch: 'feature',
        head_sha: 'abc123',
        id: 55,
        event: 'pull_request',
        head_repository: {},
        conclusion: 'failure',
        actor: { login: 'developer' },
      },
    },
  };
  const files = [
    { filename: 'src/app.py', changes: 10 },
    { filename: 'docs/readme.md', changes: 2 },
  ];
  const github = {
    rest: {
      pulls: {
        get: async () => ({
          data: {
            number: 15,
            head: { ref: 'feature', sha: 'abc123', repo: { full_name: 'octo/demo' } },
            labels: [{ name: 'autofix:clean' }],
            title: 'Update app',
            draft: false,
          },
        }),
        list: async () => ({ data: [] }),
        listFiles: async () => ({ data: files }),
      },
      repos: {
        getCommit: async () => ({ data: { commit: { message: 'Update app' } } }),
      },
      issues: {
        listComments: async () => ({ data: [] }),
      },
    },
    paginate: async (fn, params) => {
      if (fn === github.rest.pulls?.list) {
        return [];
      }
      if (fn === github.rest.pulls?.listFiles) {
        return files;
      }
      return [];
    },
  };
  process.env.AUTOFIX_OPT_IN_LABEL = 'autofix:clean';
  process.env.AUTOFIX_PATCH_LABEL = 'autofix:patch';
  process.env.AUTOFIX_MAX_FILES = '40';
  process.env.AUTOFIX_MAX_CHANGES = '800';
  await resolveAutofixContext({ github, context, core });
  assert.equal(core.outputs.found, 'true');
  assert.equal(core.outputs.pr, '15');
  assert.equal(core.outputs.small_eligible, 'true');
  assert.equal(core.outputs.file_count, '2');
});

test('inspectFailingJobs classifies trivial failures', async () => {
  const core = createCore();
  const context = {
    repo: { owner: 'octo', repo: 'demo' },
    payload: { workflow_run: { id: 9, conclusion: 'failure' } },
  };
  const jobs = [
    { name: 'lint check', conclusion: 'failure' },
    { name: 'lint extras', conclusion: 'failure' },
  ];
  const github = {
    rest: {
      actions: {
        listJobsForWorkflowRun: async () => ({ data: { jobs } }),
      },
    },
    paginate: async () => jobs,
  };
  process.env.AUTOFIX_TRIVIAL_KEYWORDS = 'lint';
  await inspectFailingJobs({ github, context, core });
  assert.equal(core.outputs.trivial, 'true');
  assert.equal(core.outputs.count, '2');
});

test('evaluateAutofixRerunGuard detects duplicate patches', async () => {
  const core = createCore();
  const context = { repo: { owner: 'octo', repo: 'demo' } };
  const comments = [
    { body: '<!-- autofix-meta: head=abc123 --> already done' },
  ];
  const github = {
    rest: {
      issues: {
        listComments: async () => ({ data: comments }),
      },
    },
    paginate: async () => comments,
  };
  process.env.PR_NUMBER = '10';
  process.env.HEAD_SHA = 'abc123';
  process.env.SAME_REPO = 'false';
  process.env.HAS_PATCH_LABEL = 'true';
  await evaluateAutofixRerunGuard({ github, context, core });
  assert.equal(core.outputs.skip, 'true');
  assert.equal(core.outputs.reason, 'duplicate-patch');
});

test('ensureAutofixComment posts comment with rerun link', async () => {
  const core = createCore();
  const context = { repo: { owner: 'octo', repo: 'demo' }, payload: { workflow_run: { id: 77 } } };
  let created = null;
  const github = {
    rest: {
      issues: {
        listComments: async () => ({ data: [] }),
        createComment: async payload => {
          created = payload;
        },
      },
    },
    paginate: async (fn, params) => {
      assert.equal(fn, github.rest.issues.listComments);
      assert.equal(params.issue_number, 42);
      return [];
    },
  };

  process.env.PR_NUMBER = '42';
  process.env.HEAD_SHA = 'abc123def4567890';
  process.env.FILE_LIST = 'src/app.py\ntests/test_app.py';
  process.env.GATE_RUN_URL = 'https://example.test/run';
  process.env.GATE_RERUN_TRIGGERED = 'true';

  await ensureAutofixComment({ github, context, core });

  assert.ok(created, 'Expected comment to be created');
  assert.equal(created.owner, 'octo');
  assert.equal(created.repo, 'demo');
  assert.equal(created.issue_number, 42);
  assert.match(created.body, /Autofix applied/);
  assert.match(created.body, /src\/app.py/);
  assert.match(created.body, /Gate rerun: \[View Gate run\]\(https:\/\/example.test\/run\)/);

  delete process.env.PR_NUMBER;
  delete process.env.HEAD_SHA;
  delete process.env.FILE_LIST;
  delete process.env.GATE_RUN_URL;
  delete process.env.GATE_RERUN_TRIGGERED;
});

test('ensureAutofixComment skips when marker present', async () => {
  const core = createCore();
  const context = { repo: { owner: 'octo', repo: 'demo' }, payload: { workflow_run: { id: 88 } } };
  const comments = [
    { body: '<!-- autofix-meta: head=abc123def4567890 --> existing' },
  ];
  const github = {
    rest: {
      issues: {
        listComments: async () => ({ data: comments }),
        createComment: async () => {
          assert.fail('createComment should not be called when marker exists');
        },
      },
    },
    paginate: async () => comments,
  };

  process.env.PR_NUMBER = '99';
  process.env.HEAD_SHA = 'abc123def4567890';

  await ensureAutofixComment({ github, context, core });

  delete process.env.PR_NUMBER;
  delete process.env.HEAD_SHA;
});

test('updateFailureTracker opens issue when cooldown passes', async () => {
  const core = createCore();
  const context = {
    repo: { owner: 'octo', repo: 'demo' },
    payload: { workflow_run: { id: 30, name: 'Gate', html_url: 'run-url' } },
  };
  let createdIssue = null;
  const github = {
    rest: {
      actions: {
        listJobsForWorkflowRun: async () => ({ data: { jobs: [{ id: 1, name: 'tests', conclusion: 'failure', status: 'completed' }] } }),
        getEnvironmentVariable: async () => { throw new Error('no env'); },
        updateEnvironmentVariable: async () => {},
        downloadJobLogsForWorkflowRun: async () => ({ data: Buffer.from('') }),
      },
      issues: {
        listForRepo: async () => ({ data: [] }),
        create: async payload => {
          createdIssue = payload;
          return { data: { number: 100 } };
        },
      },
    },
  };
  process.env.PR_NUMBER = '5';
  process.env.NEW_ISSUE_COOLDOWN_HOURS = '0';
  process.env.COOLDOWN_RETRY_MS = '0';
  process.env.STACK_TOKENS_ENABLED = 'false';
  await updateFailureTracker({ github, context, core });
  assert.ok(createdIssue);
  assert.equal(createdIssue.owner, 'octo');
  assert.equal(createdIssue.repo, 'demo');
});

function closingPRs(nodes) {
  return { repository: { issue: {
    closedByPullRequestsReferences: { nodes, pageInfo: { hasNextPage: false } },
  } } };
}

test('resolveFailureIssuesForRecoveredPR closes matching issues', async () => {
  const core = createCore();
  const now = new Date().toISOString();
  const context = { repo: { owner: 'octo', repo: 'demo' }, payload: { workflow_run: { html_url: 'run-url' } } };
  let updated = 0;
  let commented = 0;
  const github = {
    graphql: async () => closingPRs([]),
    rest: {
      search: {
        issuesAndPullRequests: async () => ({ data: { items: [{ number: 7 }] } }),
      },
      issues: {
        get: async () => ({ data: {
          state: 'open', body: 'Occurrences: 1\nLast seen: 2024-01-01T00:00:00Z\n<!-- tracked-pr: 5 -->',
          html_url: 'issue-url', number: 7,
        } }),
        createComment: async () => { commented += 1; },
        update: async () => { updated += 1; },
      },
    },
  };
  process.env.PR_NUMBER = '5';
  process.env.RUN_URL = 'run-url';
  await resolveFailureIssuesForRecoveredPR({ github, context, core });
  assert.equal(commented, 1);
  assert.equal(updated, 1);
});

test('autoHealFailureIssues closes stale entries and writes summary', async () => {
  const core = createCore();
  const context = { repo: { owner: 'octo', repo: 'demo' } };
  let closed = 0;
  const staleTime = new Date(Date.now() - 48 * 3600_000).toISOString();
  const github = {
    graphql: async () => closingPRs([]),
    rest: {
      search: {
        issuesAndPullRequests: async () => ({ data: { items: [{ number: 11 }] } }),
      },
      issues: {
        get: async () => ({ data: { state: 'open', body: `Occurrences: 1\nLast seen: ${staleTime}` } }),
        createComment: async () => {},
        update: async () => { closed += 1; },
      },
    },
  };
  process.env.AUTO_HEAL_INACTIVITY_HOURS = '24';
  await autoHealFailureIssues({ github, context, core });
  assert.equal(closed, 1);
  assert.ok(core.summary.items.length > 0);
});

test('snapshotFailureIssues writes artifact snapshot', async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint-post-ci-'));
  const originalCwd = process.cwd();
  process.chdir(tmpDir);
  try {
    const context = { repo: { owner: 'octo', repo: 'demo' } };
    const github = {
      rest: {
        search: {
          issuesAndPullRequests: async () => ({ data: { items: [{ number: 21 }] } }),
        },
        issues: {
          listForRepo: async () => ({ data: [{ number: 21 }] }),
          get: async () => ({
            data: {
              number: 21,
              state: 'open',
              title: 'Failure',
              body: 'Occurrences: 1\nLast seen: 2024-01-01T00:00:00Z',
              html_url: 'issue-url',
              created_at: '2024-01-01T00:00:00Z',
              updated_at: '2024-01-02T00:00:00Z',
            },
          }),
        },
      },
    };
    const core = createCore();
    await snapshotFailureIssues({ github, context, core });
    const snapshotPath = path.join('artifacts', 'ci_failures_snapshot.json');
    assert.ok(fs.existsSync(snapshotPath));
    const data = JSON.parse(fs.readFileSync(snapshotPath, 'utf8'));
    assert.equal(data.issues.length, 1);
  } finally {
    process.chdir(originalCwd);
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('applyCiFailureLabel adds label and ignores duplicates', async () => {
  const core = createCore();
  const context = { repo: { owner: 'octo', repo: 'demo' } };
  let callCount = 0;
  const github = {
    rest: {
      issues: {
        addLabels: async payload => {
          callCount += 1;
          if (callCount > 1) {
            const error = new Error('duplicate');
            error.status = 422;
            throw error;
          }
          assert.equal(payload.issue_number, 99);
        },
      },
    },
  };

  await applyCiFailureLabel({ github, context, core, prNumber: '99' });
  await applyCiFailureLabel({ github, context, core, prNumber: '99' });
  assert.equal(callCount, 2);
});

test('removeCiFailureLabel removes label and ignores missing labels', async () => {
  const core = createCore();
  const context = { repo: { owner: 'octo', repo: 'demo' } };
  let callCount = 0;
  const github = {
    rest: {
      issues: {
        removeLabel: async payload => {
          callCount += 1;
          if (callCount > 1) {
            const error = new Error('missing');
            error.status = 404;
            throw error;
          }
          assert.equal(payload.issue_number, 99);
        },
      },
    },
  };

  await removeCiFailureLabel({ github, context, core, prNumber: '99' });
  await removeCiFailureLabel({ github, context, core, prNumber: '99' });
  assert.equal(callCount, 2);
});


// Execute the authored workflow script, not a parallel test-only coordinator.
function trackerWorkflowScript() {
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-46-post-ci.yml'), 'utf8');
  const step = workflow.split('      - name: Track completed Gate and snapshot\n')[1];
  assert.ok(step, 'tracker step must remain wired');
  const block = step.split('          script: |\n')[1].split('      - name:')[0];
  assert.match(workflow, /path: artifacts\/ci_failures_snapshot.json/);
  assert.match(workflow, /failure-tracker:[\s\S]*issues: write/);
  return block.split('\n').filter(line => line.trim()).map(line => {
    assert.ok(line.startsWith('            '));
    return line.slice(12);
  }).join('\n');
}

function trackerReplayHarness() {
  const issues = [];
  const comments = [];
  const writes = [];
  const calls = [];
  const run = {
    id: 100, run_attempt: 1, workflow_id: 44, name: 'Gate', event: 'pull_request',
    status: 'completed', conclusion: 'failure', head_sha: 'a'.repeat(40),
    path: '.github/workflows/pr-00-gate.yml', html_url: 'https://example.test/runs/100',
    repository: { id: 10 }, head_repository: { id: 10 },
    pull_requests: [{ number: 5, head: { sha: 'b'.repeat(40) } }],
  };
  const pr = { number: 5, state: 'open', head: { sha: 'b'.repeat(40), repo: { id: 10 } } };
  const state = {
    jobs: [{ id: 1, name: 'summary', status: 'completed', conclusion: 'success' },
      { id: 2, name: 'Python CI', status: 'completed', conclusion: 'failure' },
      { id: 3, name: 'optional', status: 'completed', conclusion: 'skipped' }],
    newerRuns: [],
  };
  const graphql = async (_query, { number }) => {
    assert.ok(issues.some(issue => issue.number === number));
    if (state.linkReadFailed) throw new Error('link lookup failed');
    return closingPRs(state.closingPRs || []);
  };
  const github = { graphql, rest: {
    actions: {
      getWorkflowRun: async () => ({ data: structuredClone(state.latestRun || run) }),
      listWorkflowRuns: async () => ({ data: { workflow_runs: [run, ...state.newerRuns] } }),
      listJobsForWorkflowRunAttempt: async params => {
        calls.push(params);
        assert.equal(params.run_id, run.id);
        assert.equal(params.attempt_number, run.run_attempt);
        return { data: { jobs: state.jobs } };
      },
    },
    pulls: { get: async () => ({ data: pr }) },
    search: { issuesAndPullRequests: async ({ q }) => {
      const tag = q.match(/tracked-pr: (\d+)/);
      return { data: { items: state.searchItems || issues.filter(item => item.state === 'open'
        && (!tag || item.body.includes(`<!-- tracked-pr: ${tag[1]} -->`))) } };
    } },
    issues: {
      listForRepo: async () => ({ data: issues.filter(item => item.state === 'open') }),
      get: async ({ issue_number }) => ({ data: issues.find(item => item.number === issue_number) }),
      create: async input => {
        writes.push(['create', input]);
        const issue = { ...input, number: 200 + issues.length, state: 'open',
          created_at: new Date().toISOString(), updated_at: new Date().toISOString(),
          html_url: `https://example.test/issues/${200 + issues.length}` };
        issues.push(issue);
        return { data: issue };
      },
      update: async input => {
        writes.push(['update', input]);
        Object.assign(issues.find(item => item.number === input.issue_number), input);
      },
      createComment: async input => { comments.push(input); writes.push(['comment', input]); },
    },
  } };
  github.paginate = async (method, params) => {
    const result = await method(params);
    return result.data.workflow_runs || result.data.jobs || result.data.items || result.data;
  };
  const context = { repo: { owner: 'octo', repo: 'demo' },
    payload: { repository: { id: 10 }, workflow_run: structuredClone(run) } };
  const core = createCore();
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const execute = new AsyncFunction('require', 'github', 'context', 'core', 'process', trackerWorkflowScript());
  return { run, pr, state, issues, comments, writes, calls, context, core,
    async replay() {
      context.payload.workflow_run = structuredClone(run);
      await execute(modulePath => {
        assert.equal(modulePath, './.github/scripts/maint-post-ci.js');
        return require('../maint-post-ci');
      }, github, context, core, process);
    },
  };
}

async function inTrackerReplay(fn) {
  const originalCwd = process.cwd();
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'gate-tracker-replay-'));
  const names = ['PR_NUMBER', 'RUN_URL', 'STACK_TOKENS_ENABLED', 'NEW_ISSUE_COOLDOWN_HOURS',
    'COOLDOWN_SCOPE', 'DISABLE_FAILURE_ISSUES', 'AUTO_HEAL_INACTIVITY_HOURS', 'RATE_LIMIT_MINUTES'];
  const previous = Object.fromEntries(names.map(name => [name, process.env[name]]));
  process.chdir(temp);
  Object.assign(process.env, { STACK_TOKENS_ENABLED: 'false', NEW_ISSUE_COOLDOWN_HOURS: '12',
    COOLDOWN_SCOPE: 'global', DISABLE_FAILURE_ISSUES: 'false', AUTO_HEAL_INACTIVITY_HOURS: '24', RATE_LIMIT_MINUTES: '15' });
  try { await fn(trackerReplayHarness()); }
  finally {
    process.chdir(originalCwd);
    for (const name of names) {
      if (previous[name] === undefined) delete process.env[name];
      else process.env[name] = previous[name];
    }
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

function readTrackerSnapshot() {
  return JSON.parse(fs.readFileSync('artifacts/ci_failures_snapshot.json', 'utf8'));
}

test('authored Gate tracker replays upstream failure, recurrence, duplicate and recovery snapshots', async () => {
  await inTrackerReplay(async h => {
    await h.replay(); // Successful summary must not suppress the failed Python leg.
    assert.equal(h.issues.length, 1);
    assert.match(h.issues[0].body, /Python CI \(failure\)/);
    assert.doesNotMatch(h.issues[0].body, /optional \(skipped\)/);
    const failed = readTrackerSnapshot();
    assert.deepEqual(failed.monitored_run, { id: 100, attempt: 1, head_sha: h.run.head_sha });
    assert.equal(failed.issues[0].occurrences, 1);
    h.issues[0].body += '\nOwner investigation notes must survive recurrence.';
    h.run.id = 101;
    h.run.html_url = 'https://example.test/runs/101';
    await h.replay();
    assert.equal(h.issues.length, 1);
    assert.equal(readTrackerSnapshot().issues[0].occurrences, 2);
    assert.match(h.issues[0].body, /Owner investigation notes must survive/);
    assert.equal(h.comments.length, 1);
    await h.replay();
    assert.equal(readTrackerSnapshot().issues[0].occurrences, 2);
    h.run.id = 102;
    h.state.jobs[1].name = 'different failure'; // cooldown appends, does not create a duplicate
    await h.replay();
    assert.equal(h.issues.length, 1);
    assert.equal(readTrackerSnapshot().issues[0].occurrences, 3);
    assert.equal(h.comments.length, 1); // rate-limited without losing occurrence metadata
    h.run.id = 103;
    h.run.conclusion = 'success';
    h.state.jobs[1].conclusion = 'success';
    await h.replay();
    assert.equal(h.issues[0].state, 'closed');
    assert.doesNotMatch(h.issues[0].body, /<!-- tracked-pr: 5 -->/);
    const recovered = readTrackerSnapshot();
    assert.equal(recovered.monitored_run.id, 103);
    assert.deepEqual(recovered.issues, []);
    assert.ok(h.comments.some(item => item.body.includes('Resolution:')));
    if (process.env.TRACKER_REPLAY_OUTPUT) {
      fs.mkdirSync(process.env.TRACKER_REPLAY_OUTPUT, { recursive: true });
      fs.writeFileSync(path.join(process.env.TRACKER_REPLAY_OUTPUT, 'failure.json'), JSON.stringify(failed, null, 2));
      fs.writeFileSync(path.join(process.env.TRACKER_REPLAY_OUTPUT, 'recovery.json'), JSON.stringify(recovered, null, 2));
      fs.writeFileSync(path.join(process.env.TRACKER_REPLAY_OUTPUT, 'receipt.json'), JSON.stringify({
        synthetic: true, workflow_head: process.env.GITHUB_SHA || null,
        hosted_run_url: process.env.GITHUB_RUN_ID ? `https://github.com/${process.env.GITHUB_REPOSITORY}/actions/runs/${process.env.GITHUB_RUN_ID}` : null,
        writes: h.writes, job_attempt_reads: h.calls,
      }, null, 2));
    }
  });
});

for (const linkReadFailed of [false, true]) {
  test(`authored Gate tracker replays unfinished repair scope (link unavailable: ${linkReadFailed})`, async () => {
    await inTrackerReplay(async h => {
      await h.replay();
      const [issue] = h.issues;
      h.state.closingPRs = [{ state: 'OPEN', repository: { nameWithOwner: 'octo/demo' } }];
      h.state.linkReadFailed = linkReadFailed;
      h.run.id = 103;
      h.run.conclusion = 'success';
      h.state.jobs[1].conclusion = 'success';
      await h.replay();
      assert.equal(issue.state, 'open', 'a green Gate cannot close an unfinished repair issue');
      assert.equal(readTrackerSnapshot().issues.length, 1);
      assert.equal(h.comments.length, 0);
      assert.doesNotMatch(issue.body, /<!-- tracked-pr: 5 -->/);

      issue.body = issue.body.replace(/^Last seen: .+$/m, 'Last seen: 2024-01-01T00:00:00Z');
      h.run.id = 104;
      await h.replay();
      assert.equal(issue.state, 'open', 'inactivity cannot close an unfinished repair issue');
      h.state.closingPRs = [];
      h.state.linkReadFailed = false;
      h.run.id = 105;
      await h.replay();
      assert.equal(issue.state, 'closed', 'inactivity can drain after the closing link clears');
      assert.deepEqual(readTrackerSnapshot().issues, []);
      assert.equal(h.comments.length, 1);
      assert.match(h.comments[0].body, /^Auto-heal:/);
    });
  });
}

test('authored Gate tracker replays recovery when search still returns a retired PR tag', async () => {
  await inTrackerReplay(async h => {
    await h.replay();
    const [issue] = h.issues;
    h.state.linkReadFailed = true;
    h.run.id = 103;
    h.run.conclusion = 'success';
    h.state.jobs[1].conclusion = 'success';
    await h.replay();
    assert.equal(issue.state, 'open');
    assert.doesNotMatch(issue.body, /<!-- tracked-pr: 5 -->/);

    h.state.searchItems = [{ number: issue.number }];
    h.state.linkReadFailed = false;
    h.run.id = 104;
    await h.replay();
    assert.equal(issue.state, 'open', 'a stale search hit cannot bypass the inactivity window');
    assert.equal(h.comments.length, 0);
  });
});

for (const [name, mutate] of [
  ['fork identity', h => { h.run.head_repository.id = 11; }],
  ['missing identity', h => { delete h.context.payload.repository; }],
  ['superseded attempt', h => { h.state.latestRun = { ...h.run, run_attempt: 2 }; }],
  ['current head drift', h => { h.pr.head.sha = 'c'.repeat(40); }],
  ['newer Gate run', h => { h.state.newerRuns.push({ ...h.run, id: 999 }); }],
  ['new merge SHA on the same PR head', h => { h.state.newerRuns.push({ ...h.run, id: 999, head_sha: 'd'.repeat(40) }); }],
  ['non-Gate workflow', h => { h.run.path = '.github/workflows/other.yml'; }],
  ['incomplete implementation job', h => { h.state.jobs[1].status = 'in_progress'; }],
]) {
  test(`authored Gate tracker refuses ${name} before writing`, async () => {
    await inTrackerReplay(async h => {
      mutate(h);
      await h.replay();
      assert.deepEqual(h.writes, []);
      assert.equal(fs.existsSync('artifacts/ci_failures_snapshot.json'), false);
    });
  });
}

test('authored Gate tracker retains other PRs in a cooldown aggregate on recovery', async () => {
  await inTrackerReplay(async h => {
    await h.replay();
    h.issues[0].body += '\n<!-- tracked-pr: 6 -->';
    const stale = new Date(Date.now() - 48 * 3_600_000).toISOString();
    h.issues[0].body = h.issues[0].body.replace(/^Last seen: .+$/m, `Last seen: ${stale}`);
    h.run.id = 101;
    h.run.conclusion = 'success';
    h.state.jobs[1].conclusion = 'success';
    await h.replay();
    assert.equal(h.issues[0].state, 'open');
    assert.doesNotMatch(h.issues[0].body, /<!-- tracked-pr: 5 -->/);
    assert.match(h.issues[0].body, /<!-- tracked-pr: 6 -->/);
  });
});


test('authored Gate tracker scans failed jobs beyond the first page', async () => {
  await inTrackerReplay(async h => {
    h.state.jobs = Array.from({ length: 100 }, (_, index) => ({
      id: index + 1, name: `passing-${index}`, status: 'completed', conclusion: 'success',
    }));
    h.state.jobs.push({ id: 101, name: 'page-two-failure', status: 'completed', conclusion: 'failure' });
    await h.replay();
    assert.match(h.issues[0].body, /page-two-failure/);
    assert.equal(h.calls[0].per_page, 100);
  });
});

test('authored Gate tracker snapshots an issue-write failure without claiming recovery', async () => {
  await inTrackerReplay(async h => {
    await h.replay();
    h.run.id = 101;
    // A failed update must not skip the same run-bound snapshot.
    const original = h.issues[0];
    Object.defineProperty(original, 'body', { get() { return 'Occurrences: 1'; }, set() { throw new Error('write denied'); } });
    await assert.rejects(h.replay(), /write denied/);
    const snapshot = readTrackerSnapshot();
    assert.equal(snapshot.monitored_run.id, 101);
    assert.equal(snapshot.issues.length, 1);
    assert.equal(snapshot.issues[0].occurrences, 1);
  });
});

test('authored Gate tracker does not heal cancelled outcomes', async () => {
  await inTrackerReplay(async h => {
    await h.replay();
    h.run.id = 101;
    h.run.conclusion = 'cancelled';
    h.state.jobs[1].conclusion = 'cancelled';
    const before = h.writes.length;
    await h.replay();
    assert.equal(h.writes.length, before);
    assert.equal(readTrackerSnapshot().issues.length, 1);
  });
});


test('snapshot uses consistent issue list despite delayed search writes', async () => {
  await inTrackerReplay(async h => {
    h.state.searchItems = [];
    await h.replay();
    assert.equal(readTrackerSnapshot().issues.length, 1);
    const closed = h.issues[0];
    closed.state = 'closed';
    // Even an older list page cannot turn a closed issue into an open failure.
    h.state.searchItems = [closed];
    const github = { rest: { issues: {
      listForRepo: async () => ({ data: [closed, { number: 999, pull_request: {} }] }),
      get: async () => ({ data: closed }),
    } } };
    await snapshotFailureIssues({ github, context: h.context, core: h.core });
    assert.deepEqual(readTrackerSnapshot().issues, []);
  });
});

for (const state of ['closed', 'open', 'unavailable']) {
  test(`inactivity retires only confirmed closed PR tags: ${state}`, async () => {
    await inTrackerReplay(async h => {
      await h.replay();
      const issue = h.issues[0];
      const stale = new Date(Date.now() - 48 * 3600_000).toISOString();
      issue.body = issue.body.replace(/^Last seen: .+$/m, `Last seen: ${stale}`);
      const github = { graphql: async () => closingPRs([]), rest: {
        search: { issuesAndPullRequests: async () => ({ data: { items: [issue] } }) },
        pulls: { get: async () => {
          if (state === 'unavailable') throw new Error('unavailable');
          return { data: { state } };
        } },
        issues: {
          get: async () => ({ data: issue }),
          update: async payload => Object.assign(issue, payload),
          createComment: async () => {},
        },
      } };
      await autoHealFailureIssues({ github, context: h.context, core: h.core });
      assert.equal(issue.state, state === 'closed' ? 'closed' : 'open');
      assert.equal(/<!-- tracked-pr: 5 -->/.test(issue.body), state !== 'closed');
    });
  });
}

test('trackedGateContext keeps the prototype getters github-script puts repo on', () => {
  // Shaped like @actions/github's Context: repo is a prototype getter, runId/sha/payload own properties.
  class GithubScriptContext {
    constructor() {
      this.payload = { workflow_run: { id: 1 }, repository: { name: 'Workflows' } };
      this.runId = 42;
      this.sha = 'abc';
    }
    get repo() {
      return { owner: 'stranske', repo: 'Workflows' };
    }
  }
  const context = new GithubScriptContext();
  const run = { id: 7, html_url: 'https://example.invalid/run/7' };

  // The old construction lost the getter: this is the TypeError Maint 46 hit on main.
  assert.equal({ ...context }.repo, undefined);

  const tracked = trackedGateContext(context, run);
  assert.deepEqual(tracked.repo, { owner: 'stranske', repo: 'Workflows' });
  assert.equal(tracked.payload.workflow_run, run);
  assert.deepEqual(tracked.payload.repository, { name: 'Workflows' });
  assert.equal(tracked.runId, 42);
  assert.equal(tracked.sha, 'abc');
  assert.deepEqual(context.payload.workflow_run, { id: 1 }); // the caller's context is not mutated
});

test('inline Gate uses its own attempt and labels the authored PR head', async t => {
  const runAttempt = process.env.GITHUB_RUN_ATTEMPT;
  process.env.GITHUB_RUN_ATTEMPT = '2';
  t.after(() => {
    if (runAttempt === undefined) delete process.env.GITHUB_RUN_ATTEMPT;
    else process.env.GITHUB_RUN_ATTEMPT = runAttempt;
  });
  const core = createCore();
  const head = 'd9cf7f4f5de926960dad94d599c9bcff02bf1295';
  const context = {
    eventName: 'pull_request',
    repo: { owner: 'stranske', repo: 'Workflows' },
    runId: 45734021349,
    sha: '65b7a91f15ca9e27f035115af57c0acb9002fd7d',
    payload: { pull_request: { number: 5202, head: { sha: head } } },
  };
  const getAttempt = [];
  const queries = [];
  const listJobsForWorkflowRunAttempt = () => {};
  const github = {
    rest: { actions: {
      getWorkflowRunAttempt: async args => {
        getAttempt.push(args);
        return { data: { id: context.runId, run_attempt: 2, head_sha: head, status: 'in_progress' } };
      },
      listJobsForWorkflowRunAttempt,
      listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
    } },
    paginate: async (method, params) => {
      queries.push({ method, ...params });
      return [{ name: 'python ci / python 3.13', conclusion: 'success', status: 'completed' }];
    },
  };

  await discoverWorkflowRuns({ github, context, core });
  assert.equal(core.outputs.head_sha, head);
  assert.equal(core.outputs.gate_run_id, '45734021349');
  assert.deepEqual(getAttempt, [{ owner: 'stranske', repo: 'Workflows', run_id: 45734021349, attempt_number: 2 }]);
  assert.deepEqual(queries, [{
    method: listJobsForWorkflowRunAttempt, owner: 'stranske', repo: 'Workflows',
    run_id: 45734021349, attempt_number: 2, per_page: 100,
  }]);
  assert.equal(JSON.parse(core.outputs.runs)[0].jobs[0].conclusion, 'success');
});

test('PR-bound Gate dispatch reports its own attempt instead of the older PR run', async () => {
  const head = '3e6c6b39a22f3f33c1352edfd4fb27e442639680';
  const attempt = Number(process.env.GITHUB_RUN_ATTEMPT || 1);
  const context = {
    eventName: 'workflow_dispatch',
    repo: { owner: 'stranske', repo: 'Workflows' },
    runId: 42257890176,
    sha: head,
    payload: { inputs: { pr_number: '4470' }, pull_request: { number: 4470, head: { sha: head } } },
  };
  const exactQueries = [];
  const github = {
    rest: { actions: {
      getWorkflowRunAttempt: async ({ run_id, attempt_number }) => {
        exactQueries.push(run_id);
        return { data: { id: run_id, run_attempt: attempt_number, head_sha: head } };
      },
      listJobsForWorkflowRunAttempt() {},
      listWorkflowRuns: async () => ({ data: { workflow_runs: [{ id: 100, head_sha: head }] } }),
      listJobsForWorkflowRun() {},
    } },
    paginate: async (_fn, { run_id }) => [{ name: 'pytest', conclusion: run_id === 100 ? 'skipped' : 'success' }],
  };

  const current = createCore();
  await discoverWorkflowRuns({ github, context, core: current });
  assert.equal(current.outputs.head_sha, head);
  assert.equal(current.outputs.gate_run_id, '42257890176');
  assert.deepEqual(exactQueries, [42257890176]);
  assert.equal(JSON.parse(current.outputs.runs)[0].jobs[0].conclusion, 'success');

  const installed = createCore();
  const oldCaller = { ...context, payload: { inputs: context.payload.inputs } };
  await discoverWorkflowRuns({ github, context: oldCaller, core: installed });
  assert.deepEqual(installed.outputs, current.outputs);

  const unrelated = createCore();
  await discoverWorkflowRuns({ github, context: { ...context, sha: 'unrelated' }, core: unrelated });
  assert.equal(unrelated.outputs.gate_run_id, '');
  assert.deepEqual(JSON.parse(unrelated.outputs.runs)[0].jobs, []);
  assert.deepEqual(exactQueries, [42257890176, 42257890176]);
});

function publishSummaryWorkflowScript() {
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-46-post-ci.yml'), 'utf8');
  const step = workflow.split('      - name: Publish summary\n')[1];
  assert.ok(step, 'publish step must remain wired');
  const block = step.split('          script: |\n')[1].split('      - name:')[0];
  return block.split('\n').filter(line => line.trim()).map(line => line.slice(12)).join('\n');
}

test('upsertGateBlockerComment removes anchored comment when Gate is green', async () => {
  const deleted = [];
  const notices = [];
  const core = {
    ...createCore(),
    notice: message => notices.push(message),
  };
  const github = {
    paginate: async () => [{ id: 55, user: { type: 'Bot', login: 'github-actions[bot]' }, body: '<!-- gate-blocker: pr=5 head=abc --> stale' }],
    rest: {
      pulls: {
        get: async () => ({ data: { number: 5, head: { sha: 'abc123' } } }),
      },
      issues: {
        listComments: async () => ({ data: [] }),
        deleteComment: async ({ comment_id }) => {
          deleted.push(comment_id);
        },
      },
    },
  };
  await upsertGateBlockerComment({
    github,
    context: { repo: { owner: 'octo', repo: 'demo' } },
    core,
    prNumber: 5,
    headSha: 'abc123',
    body: '',
  });
  assert.deepEqual(deleted, [55]);
  assert.match(notices.join('\n'), /Removed gate blocker comment because nothing blocks the merge/);
});

test('upsertGateBlockerComment preserves newer failing commit blocker when delayed older green Gate completes', async () => {
  const oldHead = 'a'.repeat(40);
  const newHead = 'b'.repeat(40);
  const deleted = [];
  const notices = [];
  const core = {
    ...createCore(),
    notice: message => notices.push(message),
  };
  const github = {
    paginate: async () => [
      {
        id: 88,
        user: { type: 'Bot', login: 'agents-workflows-bot[bot]' },
        body: `<!-- gate-blocker: pr=5 head=${newHead.slice(0, 12)} -->\n## Why this pull request is not merged\n- Python CI failed`,
      },
    ],
    rest: {
      pulls: {
        get: async ({ pull_number }) => {
          assert.equal(pull_number, 5);
          return { data: { number: 5, head: { sha: newHead } } };
        },
      },
      issues: {
        listComments: async () => ({ data: [] }),
        deleteComment: async ({ comment_id }) => {
          deleted.push(comment_id);
        },
      },
    },
  };
  await upsertGateBlockerComment({
    github,
    context: {
      repo: { owner: 'octo', repo: 'demo' },
      payload: {
        workflow_run: {
          id: 100,
          run_attempt: 1,
          workflow_id: 44,
          conclusion: 'success',
          head_sha: oldHead,
          pull_requests: [{ number: 5, head: { sha: oldHead } }],
        },
      },
    },
    core,
    prNumber: 5,
    headSha: oldHead,
    body: '',
  });
  assert.deepEqual(deleted, []);
  assert.match(notices.join('\n'), /does not match live PR #5 head/);
});

test('upsertGateBlockerComment clears a previous-head blocker when current head Gate is green', async () => {
  const deleted = [];
  const notices = [];
  const core = {
    ...createCore(),
    notice: message => notices.push(message),
  };
  const olderHead = 'a'.repeat(40);
  const currentHead = 'b'.repeat(40);
  const github = {
    paginate: async () => [{
      id: 61,
      user: { type: 'Bot', login: 'agents-workflows-bot[bot]' },
      body: `<!-- gate-blocker: pr=5 head=${olderHead.slice(0, 12)} -->\n## Why this pull request is not merged`,
    }],
    rest: {
      issues: {
        listComments: async () => ({ data: [] }),
        deleteComment: async ({ comment_id }) => {
          deleted.push(comment_id);
        },
      },
      pulls: {
        get: async () => ({ data: { head: { sha: currentHead } } }),
      },
    },
  };
  await upsertGateBlockerComment({
    github,
    context: { repo: { owner: 'octo', repo: 'demo' } },
    core,
    prNumber: 5,
    headSha: currentHead,
    body: '',
  });
  assert.deepEqual(deleted, [61]);
  assert.match(notices.join('\n'), /Removed gate blocker comment because nothing blocks the merge/);
});

test('upsertGateBlockerComment clears stale and current-head blockers without marker-only deletion', async () => {
  const deleted = [];
  const headSha = 'def4567890ab'.padEnd(40, 'c');
  const staleHead = 'abc123def456'.padEnd(40, 'd');
  const core = createCore();
  const github = {
    paginate: async () => [
      {
        id: 10,
        user: { type: 'Bot', login: 'agents-workflows-bot[bot]' },
        body: `<!-- gate-blocker: pr=5 head=${staleHead.slice(0, 12)} -->\nstale blocker`,
      },
      {
        id: 11,
        user: { type: 'Bot', login: 'agents-workflows-bot[bot]' },
        body: `<!-- gate-blocker: pr=5 head=${headSha.slice(0, 12)} -->\nstale blocker`,
      },
    ],
    rest: {
      issues: {
        listComments: async () => ({ data: [] }),
        deleteComment: async ({ comment_id }) => {
          deleted.push(comment_id);
        },
      },
      pulls: {
        get: async () => ({ data: { head: { sha: headSha } } }),
      },
    },
  };
  await upsertGateBlockerComment({
    github,
    context: { repo: { owner: 'octo', repo: 'demo' } },
    core,
    prNumber: 5,
    headSha,
    body: '',
  });
  assert.deepEqual(deleted, [10, 11]);
});

test('upsertGateBlockerComment keeps a newer head blocker when an older Gate success finishes late', async () => {
  const deleted = [];
  const notices = [];
  const core = {
    ...createCore(),
    notice: message => notices.push(message),
  };
  const olderHead = 'a'.repeat(40);
  const newerHead = 'b'.repeat(40);
  const github = {
    paginate: async () => [{
      id: 99,
      user: { type: 'Bot', login: 'agents-workflows-bot[bot]' },
      body: `<!-- gate-blocker: pr=5 head=${newerHead.slice(0, 12)} -->\n## Why this pull request is not merged`,
    }],
    rest: {
      issues: {
        deleteComment: async ({ comment_id }) => {
          deleted.push(comment_id);
        },
      },
      pulls: {
        get: async () => ({ data: { head: { sha: newerHead } } }),
      },
    },
  };
  await upsertGateBlockerComment({
    github,
    context: { repo: { owner: 'octo', repo: 'demo' } },
    core,
    prNumber: 5,
    headSha: olderHead,
    body: '',
  });
  assert.deepEqual(deleted, []);
  assert.match(notices.join('\n'), /superseded PR head/);
});

test('prepareGateBlockerPublish and upsertGateBlockerComment skip delayed older green Gate in workflow replay', async () => {
  const oldHead = 'a'.repeat(40);
  const newHead = 'b'.repeat(40);
  const deleted = [];
  const core = createCore();
  const workflowRun = {
    id: 100,
    run_attempt: 1,
    workflow_id: 44,
    path: '.github/workflows/pr-00-gate.yml',
    status: 'completed',
    conclusion: 'success',
    head_sha: oldHead,
    head_branch: 'feat/demo',
    html_url: 'https://example.test/runs/100',
    pull_requests: [{ number: 5, head: { sha: oldHead } }],
  };
  const context = {
    eventName: 'workflow_run',
    repo: { owner: 'octo', repo: 'demo' },
    payload: { workflow_run: workflowRun },
  };
  const github = {
    paginate: async (method) => {
      if (method === github.rest.issues.listComments) {
        return [
          {
            id: 91,
            user: { type: 'Bot', login: 'agents-workflows-bot[bot]' },
            body: `<!-- gate-blocker: pr=5 head=${newHead.slice(0, 12)} -->\n## Why this pull request is not merged\n- pytest failed`,
          },
        ];
      }
      if (method === github.rest.actions.listJobsForWorkflowRunAttempt) {
        return [{ id: 1, name: 'Python CI', conclusion: 'success', status: 'completed' }];
      }
      return [];
    },
    rest: {
      actions: {
        listJobsForWorkflowRunAttempt: () => {},
        getWorkflowRun: async () => ({ data: { id: 100, run_attempt: 1 } }),
        listWorkflowRuns: async () => ({ data: { workflow_runs: [workflowRun] } }),
      },
      pulls: {
        get: async () => ({ data: { number: 5, head: { sha: newHead, ref: 'feat/demo' }, body: '' } }),
        listFiles: () => {},
      },
      repos: {
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
      },
      checks: {
        listForRef: () => {},
      },
      issues: {
        listComments: () => {},
        deleteComment: async ({ comment_id }) => {
          deleted.push(comment_id);
        },
      },
    },
  };

  await prepareGateBlockerPublish({ github, context, core });
  assert.equal(core.outputs.head_sha, '');
  assert.equal(core.outputs.pr_number, '');

  // Even if upsertGateBlockerComment is called directly with the stale head, it must not delete.
  await upsertGateBlockerComment({
    github,
    context,
    core: createCore(),
    prNumber: 5,
    headSha: oldHead,
    body: '',
  });
  assert.deepEqual(deleted, []);
});

test('upsertGateBlockerComment deletes only matching PR blocker when live head recovers green', async () => {
  const oldHead = 'a'.repeat(40);
  const newHead = 'b'.repeat(40);
  const deleted = [];
  const github = {
    paginate: async () => [
      { id: 10, user: { type: 'Bot', login: 'github-actions[bot]' }, body: '<!-- gate-blocker: pr=99 head=cccccccccccc -->\nquoted from another PR' },
      { id: 55, user: { type: 'Bot', login: 'github-actions[bot]' }, body: `<!-- gate-blocker: pr=5 head=${oldHead.slice(0, 12)} -->\n## Why this pull request is not merged` },
    ],
    rest: {
      pulls: {
        get: async () => ({ data: { number: 5, head: { sha: newHead } } }),
      },
      issues: {
        listComments: async () => ({ data: [] }),
        deleteComment: async ({ comment_id }) => {
          deleted.push(comment_id);
        },
      },
    },
  };
  await upsertGateBlockerComment({
    github,
    context: { repo: { owner: 'octo', repo: 'demo' }, payload: {} },
    core: createCore(),
    prNumber: 5,
    headSha: newHead,
    body: '',
  });
  assert.deepEqual(deleted, [55]);
});

test('upsertGateBlockerComment skips delete when a newer Gate run supersedes the same head', async () => {
  const sameHead = 'a'.repeat(40);
  const deleted = [];
  const github = {
    paginate: async () => [
      { id: 55, user: { type: 'Bot', login: 'github-actions[bot]' }, body: `<!-- gate-blocker: pr=5 head=${sameHead.slice(0, 12)} -->\n## Why this pull request is not merged` },
    ],
    rest: {
      pulls: {
        get: async () => ({ data: { number: 5, head: { sha: sameHead, ref: 'feat/demo' } } }),
      },
      actions: {
        getWorkflowRun: async () => ({ data: { id: 100, run_attempt: 1 } }),
        listWorkflowRuns: async () => ({
          data: {
            workflow_runs: [
              { id: 101, run_attempt: 1, head_sha: sameHead, pull_requests: [{ number: 5, head: { sha: sameHead } }] },
              { id: 100, run_attempt: 1, head_sha: sameHead, pull_requests: [{ number: 5, head: { sha: sameHead } }] },
            ],
          },
        }),
      },
      issues: {
        listComments: async () => ({ data: [] }),
        deleteComment: async ({ comment_id }) => {
          deleted.push(comment_id);
        },
      },
    },
  };
  await upsertGateBlockerComment({
    github,
    context: {
      repo: { owner: 'octo', repo: 'demo' },
      payload: {
        workflow_run: {
          id: 100,
          run_attempt: 1,
          workflow_id: 44,
          head_sha: sameHead,
          head_branch: 'feat/demo',
        },
      },
    },
    core: createCore(),
    prNumber: 5,
    headSha: sameHead,
    body: '',
  });
  assert.deepEqual(deleted, []);
});

test('upsertGateBlockerComment skips stale failing update and fails closed when PR lookup errors', async () => {
  const oldHead = 'a'.repeat(40);
  const newHead = 'b'.repeat(40);
  const updates = [];
  const deleted = [];
  const warnings = [];
  const core = {
    ...createCore(),
    warning: message => warnings.push(message),
  };
  const staleGithub = {
    paginate: async () => [
      { id: 77, user: { type: 'Bot', login: 'github-actions[bot]' }, body: `<!-- gate-blocker: pr=5 head=${newHead.slice(0, 12)} -->\n## Why this pull request is not merged` },
    ],
    rest: {
      pulls: {
        get: async () => ({ data: { number: 5, head: { sha: newHead } } }),
      },
      issues: {
        listComments: async () => ({ data: [] }),
        updateComment: async input => updates.push(input),
        createComment: async input => updates.push(input),
      },
    },
  };
  await upsertGateBlockerComment({
    github: staleGithub,
    context: { repo: { owner: 'octo', repo: 'demo' }, payload: {} },
    core,
    prNumber: 5,
    headSha: oldHead,
    body: '## Why this pull request is not merged\n- stale failure',
  });
  assert.deepEqual(updates, []);

  const failingLookupGithub = {
    paginate: async () => [
      { id: 77, user: { type: 'Bot', login: 'github-actions[bot]' }, body: `<!-- gate-blocker: pr=5 head=${newHead.slice(0, 12)} -->\n## Why this pull request is not merged` },
    ],
    rest: {
      pulls: {
        get: async () => {
          throw new Error('PR lookup unavailable');
        },
      },
      issues: {
        listComments: async () => ({ data: [] }),
        deleteComment: async ({ comment_id }) => deleted.push(comment_id),
      },
    },
  };
  await upsertGateBlockerComment({
    github: failingLookupGithub,
    context: { repo: { owner: 'octo', repo: 'demo' }, payload: {} },
    core,
    prNumber: 5,
    headSha: newHead,
    body: '',
  });
  assert.deepEqual(deleted, []);
  assert.match(warnings.join('\n'), /PR lookup unavailable/);
});

test('upsertGateBlockerComment updates anchored comment when blocker body present', async () => {
  const updates = [];
  const headSha = 'a'.repeat(40);
  const core = createCore();
  const github = {
    paginate: async () => [
      {
        id: 77,
        user: { type: 'Bot', login: 'agents-workflows-bot[bot]' },
        body: `<!-- gate-blocker: pr=5 head=${headSha.slice(0, 12)} -->\nold body`,
      },
    ],
    rest: {
      pulls: {
        get: async () => ({ data: { number: 5, head: { sha: headSha } } }),
      },
      issues: {
        listComments: async () => ({ data: [] }),
        updateComment: async input => {
          updates.push(input);
        },
        createComment: async () => {
          throw new Error('createComment should not run when updating');
        },
      },
    },
  };
  const blockerBody = '## Why this pull request is not merged\n- Python CI failed';
  await upsertGateBlockerComment({
    github,
    context: { repo: { owner: 'octo', repo: 'demo' }, payload: {} },
    core,
    prNumber: 5,
    headSha,
    body: blockerBody,
  });
  assert.equal(updates.length, 1);
  assert.match(updates[0].body, /<!-- gate-blocker: pr=5 head=/);
  assert.ok(updates[0].body.includes(blockerBody));
});

test('Publish summary warns and completes when the comment write is rejected', async () => {
  const warnings = [];
  const core = { ...createCore(), warning: message => warnings.push(message) };
  const headSha = 'c'.repeat(40);
  const writes = [];
  const github = {
    paginate: async () => [],
    rest: {
      issues: {
        listComments: async () => ({ data: [] }),
        createComment: async input => {
          writes.push(input);
          throw new Error('comment write rejected');
        },
      },
      pulls: { get: async () => ({ data: { head: { sha: headSha } } }) },
    },
  };
  const context = { repo: { owner: 'octo', repo: 'demo' }, payload: {} };
  const names = ['SUMMARY_BODY', 'REFRESH_COMMENT', 'PR_NUMBER', 'HEAD_SHA'];
  const previous = Object.fromEntries(names.map(name => [name, process.env[name]]));
  Object.assign(process.env, {
    SUMMARY_BODY: '## Why this pull request is not merged\n- Python CI failed',
    REFRESH_COMMENT: 'true',
    PR_NUMBER: '5',
    HEAD_SHA: headSha,
  });
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const execute = new AsyncFunction('require', 'github', 'context', 'core', 'process', publishSummaryWorkflowScript());
  try {
    await execute(modulePath => {
      assert.equal(modulePath, './.github/scripts/comment-dedupe.js');
      return require('../comment-dedupe');
    }, github, context, core, process);
  } finally {
    for (const name of names) {
      if (previous[name] === undefined) delete process.env[name];
      else process.env[name] = previous[name];
    }
  }
  assert.equal(writes.length, 1, 'the comment write must have been attempted');
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /Could not refresh the Gate summary comment: comment write rejected/);
});

test('blocker facts name a closing PR only when GitHub records it as the closer', async () => {
  const facts = async (closer, state = 'closed') => {
    const calls = [];
    const github = {
      paginate: async () => [],
      rest: {
        pulls: { listFiles() {} },
        issues: { get: async () => ({ data: { state } }) },
      },
      graphql: async (_query, variables) => {
        calls.push(variables);
        if (closer instanceof Error) throw closer;
        return { repository: { issue: { timelineItems: { nodes: [{ closer }] } } } };
      },
    };
    const core = { warning() {} };
    const pull = { number: 7, body: 'Closes #5', head: { ref: 'x' } };
    const result = await collectBlockerFacts({ github, owner: 'o', repo: 'r', pull, core });
    return { issue: result.source_issue, calls };
  };
  const closedBy = (name, merged = true) => ({ number: 6, merged, repository: { nameWithOwner: name } });

  const closed = await facts(closedBy('o/r'));
  assert.equal(closed.issue.closed_by_pr, 6);
  assert.deepEqual(closed.calls, [{ owner: 'o', repo: 'r', number: 5 }]);
  // Closed by hand (no closer), by another repository, by an unmerged PR, or unreadable: no claim.
  for (const closer of [null, {}, closedBy('o/other'), closedBy('o/r', false), new Error('x')]) {
    const { issue } = await facts(closer);
    assert.equal(issue.state, 'closed');
    assert.equal('closed_by_pr' in issue, false);
  }
  assert.equal((await facts(closedBy('o/r'), 'open')).calls.length, 0);
});

const blockerComment = (id, user, prefix = '') => ({
  id,
  user,
  body: `${prefix}<!-- gate-blocker: pr=5 head=${'a'.repeat(12)} -->\n## Why this pull request is not merged\n- old`,
});
const BLOCKER_BOT = { type: 'Bot', login: 'agents-workflows-bot[bot]' };
const BLOCKER_HUMAN = { type: 'User', login: 'someone' };

async function publishBlocker(comments, body, { liveBase, workflowRun, newerRuns = [] } = {}) {
  const headSha = 'a'.repeat(40);
  const calls = { deleted: [], updated: [], created: 0 };
  const github = {
    paginate: async () => comments,
    rest: {
      pulls: { get: async () => ({ data: { number: 5, head: { sha: headSha }, base: liveBase } }) },
      actions: {
        listWorkflowRuns: async () => ({ data: { workflow_runs: newerRuns } }),
      },
      issues: {
        listComments() {},
        deleteComment: async ({ comment_id }) => { calls.deleted.push(comment_id); },
        updateComment: async ({ comment_id }) => { calls.updated.push(comment_id); },
        createComment: async () => { calls.created += 1; },
      },
    },
  };
  await upsertGateBlockerComment({
    github, core: createCore(), prNumber: 5, headSha, body,
    context: { repo: { owner: 'octo', repo: 'demo' }, payload: { workflow_run: workflowRun } },
  });
  return calls;
}

test('a delayed green Gate keeps the blocker after the PR is retargeted at the same head', async () => {
  const head = { sha: 'a'.repeat(40) };
  const originalBase = { ref: 'main', sha: 'b'.repeat(40) };
  const workflowRun = {
    id: 100,
    run_attempt: 1,
    workflow_id: 44,
    conclusion: 'success',
    head_sha: head.sha,
    pull_requests: [{ number: 5, head, base: originalBase }],
  };
  const comments = [blockerComment(55, BLOCKER_BOT)];
  const retargeted = await publishBlocker(comments, '', {
    workflowRun,
    liveBase: { ...originalBase, ref: 'release' },
  });
  assert.deepEqual(retargeted.deleted, []);

  const sameBranch = await publishBlocker(comments, '', {
    workflowRun,
    liveBase: { ...originalBase, sha: 'c'.repeat(40) },
  });
  assert.deepEqual(sameBranch.deleted, [55]);
});

test('a newer Gate explicitly linked to a different PR does not suppress blocker cleanup', async () => {
  const head = { sha: 'a'.repeat(40) };
  const workflowRun = {
    id: 100,
    run_attempt: 1,
    workflow_id: 44,
    conclusion: 'success',
    head_sha: head.sha,
    head_branch: 'feat/demo',
    pull_requests: [{ number: 5, head }],
  };
  const comments = [blockerComment(55, BLOCKER_BOT)];
  const newerRun = { ...workflowRun, id: 101, pull_requests: [{ number: 6, head }] };
  const cleanup = await publishBlocker(comments, '', { workflowRun, newerRuns: [newerRun] });
  assert.deepEqual(cleanup.deleted, [55]);

  const unassociatedRun = { ...newerRun, pull_requests: [] };
  const possiblySuperseded = await publishBlocker(comments, '', {
    workflowRun,
    newerRuns: [unassociatedRun],
  });
  assert.deepEqual(possiblySuperseded.deleted, []);
});

test('a comment that only quotes the blocker marker is never deleted or replaced', async () => {
  const quotes = [
    blockerComment(1, BLOCKER_HUMAN),
    blockerComment(2, BLOCKER_HUMAN, 'The bot says:\n'),
    blockerComment(3, BLOCKER_BOT, 'Review note:\n'),
    blockerComment(4, undefined),
    blockerComment(5, { type: 'Bot', login: 'coderabbitai[bot]' }),
  ];
  assert.deepEqual((await publishBlocker([...quotes, blockerComment(9, BLOCKER_BOT)], '')).deleted, [9]);
  const body = '## Why this pull request is not merged\n- Python CI failed';
  assert.deepEqual((await publishBlocker([...quotes, blockerComment(9, BLOCKER_BOT)], body)).updated, [9]);
  const onlyQuotes = await publishBlocker(quotes, body);
  assert.deepEqual(onlyQuotes, { deleted: [], updated: [], created: 1 });
});

test('a run from another workflow named Gate publishes no blocker facts', async () => {
  const head = 'a'.repeat(40);
  const publish = async source => {
    const core = createCore();
    const run = {
      ...source, id: 100, run_attempt: 1, workflow_id: 44, name: 'Gate', status: 'completed',
      conclusion: 'success', head_sha: head, head_branch: 'feat/demo',
      pull_requests: [{ number: 5, head: { sha: head } }],
    };
    const github = {
      paginate: async () => [],
      rest: {
        actions: {
          listJobsForWorkflowRunAttempt() {},
          getWorkflowRun: async () => ({ data: run }),
          listWorkflowRuns: async () => ({ data: { workflow_runs: [run] } }),
        },
        pulls: {
          get: async () => ({ data: { number: 5, head: { sha: head, ref: 'feat/demo' }, body: '' } }),
          listFiles: async () => ({ data: [] }),
        },
        repos: { getCombinedStatusForRef: async () => ({ data: { statuses: [] } }) },
        checks: { listForRef() {} },
      },
    };
    await prepareGateBlockerPublish({
      github, core,
      context: { eventName: 'workflow_run', repo: { owner: 'octo', repo: 'demo' }, payload: { workflow_run: run } },
    });
    return core.outputs;
  };
  assert.equal((await publish({ path: '.github/workflows/pr-00-gate.yml' })).head_sha, head);
  for (const source of [{ path: '.github/workflows/other.yml' }, {}]) {
    const outputs = await publish(source);
    assert.equal(outputs.head_sha, '');
    assert.equal(outputs.pr_number, '');
  }
});

test('a failed optional read leaves that fact unread instead of stopping the report', async () => {
  const gone = async () => { throw new Error('Not Found'); };
  const read = (listFiles, get) => collectBlockerFacts({
    github: { rest: { pulls: { listFiles }, issues: { get } } },
    owner: 'o', repo: 'r', core: createCore(), pull: { number: 7, body: 'Closes #5', head: { ref: 'x' } },
  });
  const noIssue = await read(async () => ({ data: [{ filename: 'a.py' }] }), gone);
  assert.deepEqual(noIssue.pr_files, ['a.py']);
  assert.deepEqual(noIssue.source_issue, { read: false, reason: 'source issue #5 could not be read' });
  const noFiles = await read(gone, async () => ({ data: { state: 'open' } }));
  assert.equal(noFiles.pr_files, null);
  assert.equal(noFiles.source_issue.state, 'open');
});

test('every page of PR files counts against the blocker API budget', async () => {
  const read = async (total, apiBudget) => {
    let calls = 0;
    const facts = await collectBlockerFacts({
      github: {
        rest: {
          pulls: {
            listFiles: async ({ page, per_page }) => {
              calls += 1;
              const left = Math.max(0, total - (page - 1) * per_page);
              return { data: Array.from({ length: Math.min(per_page, left) }, (_, i) => ({ filename: `f${page}-${i}` })) };
            },
          },
          issues: { get: async () => { calls += 1; return { data: { state: 'open' } }; } },
        },
      },
      owner: 'o', repo: 'r', core: createCore(), apiBudget,
      pull: { number: 7, body: 'Closes #5', head: { ref: 'x' } },
    });
    return { calls, files: facts.pr_files?.length ?? null, state: facts.source_issue.state };
  };
  assert.deepEqual(await read(250, 18), { calls: 4, files: 250, state: 'open' });
  assert.deepEqual(await read(1900, 18), { calls: 17, files: null, state: 'open' });
  assert.deepEqual(await read(250, 4), { calls: 3, files: null, state: 'open' });
});
