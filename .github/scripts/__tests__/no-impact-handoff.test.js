'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { inspectReceiverSlot, matchesBinding, verifyWriterArtifact, verifyWriterRun, RECEIVER, CALLER } =
  require('../consumer_sync/no_impact_handoff');

const base = '89f5c9b84d4b7f0b605101b5dff323fc971a8846';
const prior = '19cd4c27e902fc8334e2558d8c86f64f13e956ab';
const merged = '56b4eeba25ccbbc53cf314ba2d77a786d57baf4e';
const binding = { plan_id: 'sha256:856033459e0c2b6136d7438721e8a489707de3fe35fd2ef6ea528e76403cb104',
  plan_scope: 'source-delta', scope_base_sha: 'c4302cebccec3fd6c2f56715e16f55f93037a739',
  source_commit: '3562ab63febeb2134e57b6191ed3892050449186' };

function retainedPredecessorFixture() {
  const row = { number: 894, state: 'closed', merged_at: '2026-12-03T20:09:23Z', merge_commit_sha: merged,
    head: { sha: prior, ref: 'sync/workflows-delivery', repo: { full_name: RECEIVER } },
    base: { ref: 'main', repo: { full_name: RECEIVER } } };
  return { row, getRef: async () => prior, get: async (_, resource, request) => {
    if (resource === 'pulls') return request.state === 'closed' ? [row] : [];
    assert.equal(resource, 'compare/' + merged + '...' + base);
    return { status: 'ahead', merge_base_commit: { sha: merged } };
  } };
}

test('exact LMS merged predecessor can be carried to the atomic stable-ref compare', async () => {
  const f = retainedPredecessorFixture();
  assert.equal(await inspectReceiverSlot({ ...f, receiverHead: base }), prior);
});

test('current occupied owner is refused before obtaining a ref or touching a writer', async () => {
  await assert.rejects(inspectReceiverSlot({ receiverHead: base,
    getRef: () => assert.fail('a live owner must stop the ref read'), get: async () => [{ number: 895 }],
  }), /native_no_impact_receiver_occupied/);
});

test('closed unmerged or moved predecessor cannot authorize a replacement', async () => {
  const f = retainedPredecessorFixture();
  const stale = { ...f, getRef: (() => { let calls = 0; return async () => (++calls === 1 ? prior : base); })() };
  await assert.rejects(inspectReceiverSlot({ ...stale, receiverHead: base }), /receiver_ref_changed/);
  f.row.merged_at = null;
  await assert.rejects(inspectReceiverSlot({ ...f, receiverHead: base }), /predecessor_not_merged/);
});

test('same plan digest with different range refuses both endpoint substitutions', () => {
  assert.equal(matchesBinding(binding, { ...binding }), true);
  assert.equal(matchesBinding(binding, { ...binding, scope_base_sha: 'f'.repeat(40) }), false);
  assert.equal(matchesBinding(binding, { ...binding, source_commit: 'e'.repeat(40) }), false);
});

function artifactFixture() {
  const stage = { runId: 123, pr: 895, head: 'b'.repeat(40), base, binding };
  const run = { head_sha: 'c'.repeat(40), repository: { id: 1234 } };
  const result = { ...binding, repo: RECEIVER, pr: stage.pr, native_signed_head: stage.head,
    consumer_head_sha: base, status: 'created_pr', sync_phase: 'promote', expected_branch: 'sync/workflows-delivery' };
  const name = 'consumer-sync-result-stranske-learning-management-system';
  const job = { steps: [{ name: 'Upload sync result artifact', status: 'completed', conclusion: 'success',
    started_at: '2026-12-03T21:50:00Z', completed_at: '2026-12-03T21:50:30Z' }] };
  const artifact = { id: 771, name, expired: false, created_at: '2026-12-03T21:50:15Z',
    workflow_run: { id: stage.runId, head_sha: run.head_sha,
      repository_id: run.repository.id, head_repository_id: run.repository.id } };
  const withRetry = async call => {
    const zip = execFileSync('python3', ['-c', `import sys, io, zipfile
out=io.BytesIO()
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
 z.writestr(zipfile.ZipInfo('stranske-learning-management-system.json'),sys.stdin.read())
sys.stdout.buffer.write(out.getvalue())`], { input: JSON.stringify(result) });
    const data = { ...artifact, size_in_bytes: zip.length,
      digest: 'sha256:' + createHash('sha256').update(zip).digest('hex') };
    return call({ rest: { actions: {
      listWorkflowRunArtifacts: async () => ({ data: { total_count: 1, artifacts: [{ id: artifact.id, name }] } }),
      getArtifact: async () => ({ data }),
      downloadArtifact: async () => ({ data: zip }),
    } } });
  };
  return { result, artifact, stage, run, job, withRetry, context: { repo: { owner: 'stranske', repo: 'Workflows' } } };
}
test('ordinary writer result binds native staged PR, signed head, live base and exact range', async () => {
  const f = artifactFixture();
  await verifyWriterArtifact(f);
  f.result.native_signed_head = 'f'.repeat(40);
  await assert.rejects(verifyWriterArtifact(f), /native_no_impact_writer_result_mismatch/);
  f.result.native_signed_head = f.stage.head;
  f.result.scope_base_sha = 'f'.repeat(40);
  await assert.rejects(verifyWriterArtifact(f), /native_no_impact_writer_result_mismatch/);
  f.result.scope_base_sha = binding.scope_base_sha;
  f.result.source_commit = 'f'.repeat(40);
  await assert.rejects(verifyWriterArtifact(f), /native_no_impact_writer_result_mismatch/);
});

test('successful caller and sync job still refuse skipped actual PR creation', async () => {
  const sha = 'd'.repeat(40);
  const run = { run_attempt: 1, id: 170, head_sha: sha, path: CALLER, event: 'workflow_dispatch',
    head_branch: 'main', status: 'completed', conclusion: 'success', repository: { id: 30 }, head_repository: { id: 30 },
    referenced_workflows: [{ sha, ref: 'refs/heads/main',
      path: 'stranske/Workflows/.github/workflows/maint-68-sync-consumer-repos.yml@' + sha }] };
  const jobs = ['qualify', 'stage / verify-native-no-impact', 'stage / Sync ' + RECEIVER].map(name => ({
    name, run_id: run.id, run_attempt: 1, head_sha: sha, conclusion: 'success', steps: [
      { name: 'Create sync PR', status: 'completed', conclusion: 'skipped' },
    ],
  }));
  const withRetry = call => call({ rest: { actions: {
    getWorkflowRun: async () => ({ data: run }),
    listJobsForWorkflowRunAttempt: async () => ({ data: { total_count: jobs.length, jobs } }),
  } } });
  await assert.rejects(verifyWriterRun({ stage: { runId: run.id, attempt: 1 }, withRetry,
    context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: { repository: { id: 30, default_branch: 'main' } } },
  }), /native_no_impact_writer_step_not_executed/);
});

test('terminal native read rejects a run that retried after its exact attempt archive was authenticated', async () => {
  const fixture = artifactFixture();
  const { readFileSync } = require('node:fs');
  const run = Object.assign(fixture.run, {
    id: fixture.stage.runId, path: CALLER, event: 'workflow_dispatch', head_branch: 'main',
    status: 'completed', conclusion: 'success', run_attempt: 1, head_repository: fixture.run.repository,
    updated_at: '2026-12-03T21:51:00Z',
    referenced_workflows: [{ sha: fixture.run.head_sha, ref: 'refs/heads/main',
      path: 'stranske/Workflows/.github/workflows/maint-68-sync-consumer-repos.yml@' + fixture.run.head_sha }],
  });
  const jobs = ['qualify', 'stage / verify-native-no-impact', 'stage / Sync ' + RECEIVER].map(name => ({
    name, run_id: run.id, run_attempt: 1, head_sha: run.head_sha, conclusion: 'success', steps: [
      { name: 'Create sync PR', status: 'completed', conclusion: 'success' }, ...fixture.job.steps,
    ],
  }));
  let reads = 0, retryAfterArchive = false;
  const withRetry = call => fixture.withRetry(client => call({ rest: {
    repos: { getContent: async ({ path }) => ({ data: { encoding: 'base64', content: readFileSync(path).toString('base64') } }) },
    actions: { ...client.rest.actions,
      getWorkflowRun: async () => ({ data: ++reads === 2 && retryAfterArchive
        ? { ...run, run_attempt: 2, status: 'queued', updated_at: '2026-12-03T21:51:01Z' } : run }),
      listJobsForWorkflowRunAttempt: async () => ({ data: { total_count: jobs.length, jobs } }),
    },
  } }));
  const context = { ...fixture.context, payload: { repository: { id: run.repository.id, default_branch: 'main' } } };
  const inputs = { stage: { ...fixture.stage, attempt: 1 }, withRetry, context };
  assert.equal((await verifyWriterRun(inputs)).attempt, 1);
  assert.equal(reads, 2);
  reads = 0;
  retryAfterArchive = true;
  await assert.rejects(verifyWriterRun(inputs), /native_no_impact_attempt_changed/);
  assert.equal(reads, 2);
});
