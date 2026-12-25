'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('fs'), os=require('os'), path=require('path');
const {createHash}=require('crypto');
const {parseRecoverySelector,assessmentIdentity}=require('../verification_event.js');
const {acquireRetainedExecution,guardRecoveryHistory,publishRetainedReport}=require('../verifier_pending_execution.js');
const {verification_event:event}=require('../../../tests/fixtures/verification_event/canonical.json');
const assessment=assessmentIdentity({mode:'evaluate',provider:'anthropic'});
const selector={run_id:10,run_attempt:1,artifact_id:30};
const sha=b=>createHash('sha256').update(b).digest('hex');
const {retainedExecutionFixture,step}=require('../../../tests/scripts/fixtures/retained_execution');
const fixture=change=>retainedExecutionFixture(event,change);

// The native GET observations and original ZIP are retained evidence. Transport,
// current-run identity and validator content below are mocks, never live authority.
function exact4509OriginFixture(change = () => {}) {
 const fixtures = path.join(__dirname, './fixtures');
 const data = JSON.parse(fs.readFileSync(path.join(fixtures, 'verifier-4509-origin-trace.json')));
 data.artifact = JSON.parse(fs.readFileSync(path.join(fixtures, 'verifier-4509-capture-identity.json'))).capture;
 const archive = fs.readFileSync(path.join(fixtures, 'verifier-4509-capture.zip'));
 const {readRetainedArchive} = require('../verifier_pending_execution.js');
 const members = readRetainedArchive(archive);
 const manifest = JSON.parse(members.get('verification-event-manifest.json'));
 const source = Buffer.from('// Inert validator source for mocked transport.\n');
 const comparisons = [];
 change(data);
 const {github} = retainedExecutionFixture(manifest.verification_event);
 Object.assign(github.rest.actions, {
  getWorkflowRun: async () => ({data:data.run}),
  getWorkflowRunAttempt: async params => {
   assert.equal(params.attempt_number, 1);
   return {data:data.attempt};
  },
  listJobsForWorkflowRunAttempt: async () => ({data:data.jobs, headers:{}}),
  getArtifact: async () => ({data:data.artifact}),
  downloadJobLogsForWorkflowRun: async params => {
   assert.equal(params.job_id, 128276983461);
   return {data:data.checkout_log};
  },
  downloadArtifact: async () => ({data:archive}),
 });
 github.rest.pulls = {get:async params => {
  assert.equal(params.pull_number, 4509);
  return {data:data.pull};
 }};
 Object.assign(github.rest.repos, {
  get: async () => ({data:data.repository}),
  getCommit: async params => {
   assert.equal(params.ref, 'main');
   return {data:data.default_head};
  },
  compareCommitsWithBasehead: async params => {
   const [commit, head] = params.basehead.split('...');
   assert.equal(head, data.default_head.sha);
   comparisons.push(commit);
   assert.ok(data.comparisons[commit], `Unexpected origin comparison: ${commit}`);
   return {data:data.comparisons[commit]};
  },
  getContent: async params => {
   assert.equal(params.ref, 'dfa7743b1c22a648a49e3500c084efaf5a9880c9');
   assert.equal(params.path, 'scripts/langchain/pr_verifier.py');
   return {data:{encoding:'base64', content:source.toString('base64')}};
  },
 });
 return {github, data, archive, members, manifest, comparisons, source,
  args:{github, event:manifest.verification_event, assessment:manifest.assessment_identity,
   selector:{run_id:42330898168, run_attempt:1, artifact_id:13556839741}, currentRun:42330898169}};
}

function inDirectory(fn) {
 const old=process.cwd(),dir=fs.mkdtempSync(path.join(os.tmpdir(),'retained-origin-'));process.chdir(dir);
 return Promise.resolve().then(()=>fn(dir)).finally(()=>{process.chdir(old);fs.rmSync(dir,{recursive:true,force:true});});
}
test('exact #4509 origin witness authenticates the squash merge while retaining the diverged run head', async () => inDirectory(async dir => {
 const w = exact4509OriginFixture();
 const event = w.manifest.verification_event;
 assert.equal(event.event_id, '872cfa6b5cc9d664566f1aa1ecb5dbeaf303b27bd5a96288414318455a343e9c');
 assert.equal(w.data.comparisons[event.head_sha].status, 'diverged');
 await assert.rejects(acquireRetainedExecution(w.args), /not canonical merged source/);
 assert.deepEqual(w.comparisons, [event.head_sha]);
 assert.deepEqual(fs.readdirSync(dir), []);

 w.comparisons.length = 0;
 const proof = await acquireRetainedExecution({...w.args, pullRequestTargetOrigin:true});
 assert.deepEqual(w.comparisons, [event.evaluated_sha, proof.helper_sha]);
 assert.equal(proof.source_run_head_sha, event.head_sha);
 assert.deepEqual(proof.canonical_caller, {branch:'main', sha:w.data.default_head.sha});
 assert.equal(proof.helper_sha, 'dfa7743b1c22a648a49e3500c084efaf5a9880c9');
 assert.equal(proof.reusable_sha, proof.helper_sha);
 assert.equal(proof.validator_sha256, sha(w.source));
 assert.equal(proof.artifact_id, 13556839741);
 assert.equal(proof.source_run_attempt, '1');
 assert.equal(proof.archive_sha256, w.data.artifact.digest.slice(7));
 assert.deepEqual(proof.verification_event, event);
 assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir, 'verification-recovery-origin.json'))), proof);
 assert.deepEqual(fs.readFileSync(path.join(dir, 'verification-recovery-source.zip')), w.archive);
 // Origin authentication cannot supply provider output or clear capture gaps.
 const comparison = JSON.parse(w.members.get('comparison.json'));
 for (const result of comparison.results) {
  assert.equal(result.used_llm, false);
  assert.equal(result.verdict, 'UNVERIFIABLE_INPUT');
  assert.equal(result.files_reviewed, null);
  assert.deepEqual(result.files_not_reviewed, ['scripts/ci_history.py', 'tests/scripts/test_ci_history.py']);
 }
}));

test('exact #4509 admission bridge produces a keyed native origin through the witness', async () => inDirectory(async dir => {
 const {admitOrigin} = require('../../../tools/verifier_retained_origin');
 const w = exact4509OriginFixture();
 const proof = await admitOrigin({github:w.github, manifest:w.manifest,
  selector:w.args.selector, currentRun:w.args.currentRun, directory:dir});
 const {digest} = require('../verification_event');
 assert.equal(proof.recovery_key, digest({schema:'retained-revalidation-key/v1',
  event_id:w.manifest.verification_event.event_id,
  assessment:w.manifest.assessment_identity, selector:w.args.selector}));
 assert.deepEqual(w.comparisons, [w.manifest.verification_event.evaluated_sha, proof.helper_sha]);
 assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir, 'verification-recovery-origin.json'))), proof);
 assert.deepEqual(fs.readFileSync(path.join(dir, 'verification-recovery-source.zip')), w.archive);
}));

test('exact #4509 native origin feeds Python admission and preserves later evaluation history', {timeout:30000}, async () => inDirectory(async dir => {
 const {admitOrigin} = require('../../../tools/verifier_retained_origin');
 const {spawn} = require('child_process');
 const w = exact4509OriginFixture();
 fs.writeFileSync(path.join(dir, 'verification-event-manifest.json'),
  w.members.get('verification-event-manifest.json'));
 const proof = await admitOrigin({github:w.github, manifest:w.manifest,
  selector:w.args.selector, currentRun:w.args.currentRun, directory:dir});
 const env = {...process.env, PYTHONPATH:path.resolve(__dirname, '../../..'),
  GITHUB_REPOSITORY:'stranske/Workflows', GITHUB_RUN_ID:String(w.args.currentRun),
  GITHUB_RUN_ATTEMPT:'1', VERIFICATION_RECOVERY:JSON.stringify(w.args.selector)};
 for (const name of ['VERIFIER_MODEL','VERIFIER_MODEL2','LANGCHAIN_MODEL','LANGCHAIN_SLOT_CONFIG','GITHUB_OUTPUT']) delete env[name];
 // Classify the capture against the verifier pair that produced it, not a later registry selection.
 const captured = new Map(JSON.parse(w.members.get('comparison.json')).results.map(r => [r.provider_used, r.model]));
 const registry = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../../config/model_registry.json'), 'utf8'));
 for (const selection of registry.selections) selection.model_id = captured.get(selection.provider) ?? selection.model_id;
 const registryDir = fs.mkdtempSync(path.join(os.tmpdir(), 'registry-'));
 env.LANGCHAIN_MODEL_REGISTRY_CONFIG = path.join(registryDir, 'model_registry.json');
 fs.writeFileSync(env.LANGCHAIN_MODEL_REGISTRY_CONFIG, JSON.stringify(registry));
 const revalidate = () => new Promise((resolve, reject) => {
  const child = spawn('python3', ['-m','tools.verifier_event_recovery','--revalidate-retained'], {cwd:dir, env});
  let stdout = '', stderr = '';
  child.stdout.on('data', data => {stdout += data;});
  child.stderr.on('data', data => {stderr += data;});
  child.on('error', reject);
  child.on('close', code => {
   if (code !== 0) return reject(new Error(`Revalidation exit ${code}: ${stderr}`));
   try {resolve(JSON.parse(stdout));} catch (error) {reject(error);}
  });
 });
 const record = await revalidate();
 assert.equal(record.status, 'NON_PASS');
 assert.equal(record.verdict, 'UNVERIFIABLE_INPUT');
 assert.equal(record.decision_available, false);
 assert.equal(record.provider_generation_performed, false);
 assert.equal(record.recovery_key, proof.recovery_key);
 assert.deepEqual(record.source_selector, w.args.selector);
 assert.deepEqual(record.verification_event, w.manifest.verification_event);
 assert.equal(record.capture_obligations.gaps.length, 6);
 assert.equal(record.provider_review_coverage.length, 2);
 for (const row of record.provider_review_coverage) {
  assert.equal(row.used_llm, false);
  assert.deepEqual(row.files_reviewed, []);
  assert.deepEqual(row.files_not_reviewed, ['scripts/ci_history.py','tests/scripts/test_ci_history.py']);
 }
 const retained = path.join(dir, 'retained-source', proof.archive_sha256);
 const before = new Map(fs.readdirSync(retained).map(name => [name, fs.readFileSync(path.join(retained, name))]));
 for (const [name, bytes] of w.members) assert.deepEqual(before.get(name), bytes);
 assert.deepEqual(JSON.parse(before.get('recovery-origin.json')), proof);
 assert.deepEqual(JSON.parse(before.get('unevaluated-capture.json')), record);
 // Later workspace results cannot turn historical zero coverage into a review.
 const later = Buffer.from('{"subsequent_evaluation":true}');
 fs.writeFileSync(path.join(dir, 'comparison.json'), later);
 assert.deepEqual(await revalidate(), record);
 assert.deepEqual(fs.readFileSync(path.join(dir, 'comparison.json')), later);
 for (const [name, bytes] of before) assert.deepEqual(fs.readFileSync(path.join(retained, name)), bytes);
 assert.deepEqual(fs.readFileSync(path.join(dir, 'verification-recovery-source.zip')), w.archive);
}));

test('exact #4509 witness refuses changed subjects, noncanonical code and missing origin bindings', async () => {
 const changes = [
  d => {d.pull.merged = false;},
  d => {d.pull.head.sha = '0'.repeat(40);},
  d => {d.pull.merge_commit_sha = '0'.repeat(40);},
  d => {d.pull.base.ref = 'release';},
  d => {d.pull.base.repo.full_name = 'foreign/Workflows';},
  d => {delete d.pull.merged_at;},
  d => {d.attempt.created_at = '2026-11-07T02:02:26Z';},
  d => {delete d.attempt.created_at;},
  d => {d.attempt.event = 'workflow_dispatch';},
  d => {d.comparisons[d.pull.merge_commit_sha].status = 'diverged';},
  d => {d.comparisons[d.pull.merge_commit_sha].merge_base_commit.sha = '0'.repeat(40);},
  d => {d.comparisons[d.attempt.referenced_workflows[0].sha].status = 'diverged';},
  d => {
   const sha = '0'.repeat(40);
   d.attempt.referenced_workflows[0].sha = sha;
   d.comparisons[sha] = {status:'diverged', base_commit:{sha}, merge_base_commit:{sha}};
  },
 ];
 for (const change of changes) await inDirectory(async dir => {
  const w = exact4509OriginFixture(change);
  await assert.rejects(acquireRetainedExecution({...w.args, pullRequestTargetOrigin:true}), /post-merge verification|not canonical merged source/);
  assert.deepEqual(fs.readdirSync(dir), []);
 });
});

test('selectors reject authority-bearing digests and ambiguous coercions',()=>{
 assert.deepEqual(parseRecoverySelector(JSON.stringify(selector)),selector);
 for(const value of ['null','{}','[]',' ',JSON.stringify({...selector,sha256:'a'.repeat(64)}),JSON.stringify({...selector,run_id:'10'}),JSON.stringify({...selector,run_attempt:0})]) assert.throws(()=>parseRecoverySelector(value));
});
test('authenticated source joins attempt, job, artifact, digest and actual helper checkout',async()=>inDirectory(async dir=>{
 const {github}=fixture();const proof=await acquireRetainedExecution({github,event,assessment,selector,currentRun:20});
 assert.equal(proof.helper_sha,'e'.repeat(40));assert.equal(proof.reusable_sha,'d'.repeat(40));
 assert.equal(proof.archive_sha256,sha(Buffer.from('authenticated archive')));
 assert.equal(fs.readFileSync(path.join(dir,'verification-recovery-source.zip'),'utf8'),'authenticated archive');
}));
test('foreign, ambiguous, expired, wrong-attempt and tampered archives fail before retained authority',async()=>{
 const cases=[d=>{d.run.repository.full_name='foreign/repo';},d=>{d.run.run_attempt=2;},d=>{d.run.referenced_workflows=[];},d=>{d.job.steps[0].conclusion='failure';},d=>{d.job.steps.push({...d.job.steps[0]});},d=>{d.artifact.expired=true;},d=>{d.artifact.created_at='2026-10-24T01:00:02Z';},d=>{d.artifact.workflow_run.head_repository_id=99;},d=>{d.archive=Buffer.from('tampered');},d=>{d.log=d.log.replace('path: .workflows-lib','path: foreign');},d=>{d.log+='2026-10-24T01:00:02Z [command]/usr/bin/git log -1 --format=%H\n2026-10-24T01:00:02Z '+ 'f'.repeat(40)+'\n';}];
 for(const change of cases) await inDirectory(async dir=>{
  const {github}=fixture(change);await assert.rejects(acquireRetainedExecution({github,event,assessment,selector,currentRun:20}));
  assert.equal(fs.existsSync(path.join(dir,'verification-recovery-origin.json')),false);
 });
});
const comment=(run,extra={})=>({author:'github-actions[bot]',url:`https://github.com/${event.repo}/pull/${event.pr}#issuecomment-${run}`,body:`<!-- verifier-event-state/v1 ${JSON.stringify({schema:'verifier-event-state/v1',repo:event.repo,pr:event.pr,head_sha:event.head_sha,evaluated_sha:event.evaluated_sha,run_id:String(run),run_attempt:'1',verification_event:event,assessment_identity:assessment,status:'pending',...extra})} -->`});
test('later/active assessments block recovery while unrelated and older roots do not',()=>{
 const args={event,assessment,sourceRun:10,sourceAttempt:1,currentRun:20,recoveryKey:'key'};
 assert.equal(guardRecoveryHistory({...args,comments:[comment(9),comment(20)]}),'ready');
 assert.throws(()=>guardRecoveryHistory({...args,comments:[comment(11)]}),/superseded/);
 assert.throws(()=>guardRecoveryHistory({...args,comments:[comment(10,{run_attempt:'2'})]}),/superseded/);
 const foreign=comment(11);foreign.author='untrusted';assert.equal(guardRecoveryHistory({...args,comments:[foreign]}),'ready');
});
test('publication reconciles uncertain single POST and exact duplicate without another write',async()=>{
 let posts=0;const comments=[];
 const origin={verification_event:event,assessment_identity:assessment,source_run_id:'10',source_run_attempt:'1',recovery_key:'key'};
 const manifest={verification_event:event,assessment_identity:assessment,request:{sources:[]}};
 const decision={schema:'verifier-corpus-decision/v1',repo:event.repo,pr:event.pr,head_sha:event.head_sha,evaluated_sha:event.evaluated_sha,verification_event:event,assessment_identity:assessment,run_id:'20',run_attempt:'1',verdict:'PASS',provider_verdicts:['PASS'],ci_failed:false,retained_revalidation:{recovery_key:'key'}};
 const body=`<!-- verifier-corpus-decision/v1 ${JSON.stringify(decision)} -->`;
 const github={rest:{pulls:{get:async()=>({data:{merged:true,head:{sha:event.head_sha},merge_commit_sha:event.evaluated_sha}})},issues:{listComments:async()=>({data:comments,headers:{}}),createComment:async()=>{posts++;comments.push({id:5,user:{login:'github-actions[bot]'},html_url:`https://github.com/${event.repo}/pull/${event.pr}#issuecomment-5`,body});throw new Error('response lost');}}}};
 // Publication run is excluded from ordering guards during the current run,
 // so an uncertain write needs an exact marker lookup, not generic history.
 const result=await publishRetainedReport({github,manifest,origin,body,currentRun:20});
 assert.equal(result.published,true);assert.equal(posts,1);
 const again=await publishRetainedReport({github,manifest,origin,body,currentRun:21});
 assert.equal(again.duplicate,true);assert.equal(posts,1);
});

test('new malformed authenticated target history refuses recovery but unrelated malformed history does not',()=>{
 const args={event,assessment,sourceRun:10,sourceAttempt:1,currentRun:20,recoveryKey:'key'};
 for(const mutate of [row=>{row.verification_event.event_id='f'.repeat(64);},row=>{row.assessment_identity=null;},row=>{row.run_id='unknown';},row=>{row.run_attempt='unknown';}]) {
  const input=comment(11);const row=JSON.parse(input.body.match(/ (\{.*\}) -->/)[1]);mutate(row);
  input.body=`<!-- verifier-event-state/v1 ${JSON.stringify(row)} -->`;
  assert.throws(()=>guardRecoveryHistory({...args,comments:[input]}),/malformed/);
  row.pr='999';input.body=`<!-- verifier-event-state/v1 ${JSON.stringify(row)} -->`;
  assert.equal(guardRecoveryHistory({...args,comments:[input]}),'ready');
 }
 const clipped={...comment(11),truncated:true};
 assert.throws(()=>guardRecoveryHistory({...args,comments:[clipped]}),/truncated/);
});

test('wrapper reusable and helper each require canonical merged origin with complete API proof',async()=>{
 for(const target of ['wrapper','reusable','helper','metadata','api_error']) await inDirectory(async dir=>{
  const {github,data}=fixture();
  if(target==='metadata') github.rest.repos.get=async()=>({data:{full_name:event.repo}});
  if(target==='api_error') github.rest.repos.get=async()=>{throw Object.assign(new Error('read denied'),{status:403});};
  const denied={wrapper:'c',reusable:'d',helper:'e'}[target];
  if(denied) github.rest.repos.compareCommitsWithBasehead=async p=>({data:{status:p.basehead.startsWith(denied.repeat(40))?'diverged':'ahead',base_commit:{sha:p.basehead.split('...')[0]},merge_base_commit:{sha:p.basehead.split('...')[0]}}});
  await assert.rejects(acquireRetainedExecution({github,event,assessment,selector,currentRun:20}));
  assert.equal(fs.existsSync(path.join(dir,'verification-recovery-origin.json')),false);
 });
});

test('canonical merged wrapper bytes remain eligible through a release-branch alias',async()=>inDirectory(async()=>{
 const {github}=fixture(data=>{data.run.head_branch='release-reviewed';});
 const proof=await acquireRetainedExecution({github,event,assessment,selector,currentRun:20});
 assert.equal(proof.source_run_head_sha,'c'.repeat(40));
}));

test('lost recovery terminal is reconciled only from authoritative skipped publication',async()=>{
 const {executionBinding,guardRetainedRecoveryHistory}=require('../verifier_pending_execution.js');
 for(const published of [false,true]) {
  const {github}=fixture(d=>{
   d.job.steps.find(step=>step.name==='Run LLM evaluation').conclusion='skipped';
   d.job.steps.push({...step('Publish retained revalidation through verifier lifecycle',43,'10','11'),conclusion:published?'success':'skipped'});
  });
  const input=comment(10,{execution_binding:{...executionBinding('evaluate'),retained_revalidation:true},retained_revalidation:{schema:'retained-revalidation/v1',recovery_key:'key'}});
  const args={github,event,assessment,comments:[input],sourceRun:1,currentRun:20,recoveryKey:'key',observations:[]};
  if(published) await assert.rejects(guardRetainedRecoveryHistory(args),/active or uncertain/);
  else {assert.equal(await guardRetainedRecoveryHistory(args),'ready');assert.equal(args.observations[0].publication_conclusion,'skipped');}
 }
});

test('same-run older attempt cannot be mistaken for current pending state',()=>{
 const args={event,assessment,sourceRun:1,currentRun:10,currentAttempt:2,recoveryKey:'key'};
 const pending=comment(10,{retained_revalidation:{schema:'retained-revalidation/v1',recovery_key:'key'}});
 assert.throws(()=>guardRecoveryHistory({...args,comments:[pending]}),error=>error.code==='VERIFIER_RECOVERY_PENDING');
 const row=JSON.parse(pending.body.match(/ (\{.*\}) -->/)[1]);
 Object.assign(row,{schema:'verifier-corpus-decision/v1',verdict:'PASS',provider_verdicts:['PASS'],ci_failed:false});
 delete row.status;
 const complete={...pending,body:`<!-- verifier-corpus-decision/v1 ${JSON.stringify(row)} -->`};
 assert.equal(guardRecoveryHistory({...args,comments:[complete]}),'duplicate');
});

test('publication marks possible effect before POST, never for failed preflight',async()=>{
 const origin={verification_event:event,assessment_identity:assessment,source_run_id:'10',source_run_attempt:'1',recovery_key:'key'};
 const manifest={verification_event:event,assessment_identity:assessment,request:{sources:[]}};
 const decision={schema:'verifier-corpus-decision/v1',repo:event.repo,pr:event.pr,head_sha:event.head_sha,evaluated_sha:event.evaluated_sha,verification_event:event,assessment_identity:assessment,run_id:'20',run_attempt:'1',verdict:'PASS',provider_verdicts:['PASS'],ci_failed:false,retained_revalidation:{recovery_key:'key'}};
 const body=`<!-- verifier-corpus-decision/v1 ${JSON.stringify(decision)} -->`;
 for(const changed of [false,true]) {
  let marked=false,posts=0;
  const github={rest:{pulls:{get:async()=>({data:{merged:true,head:{sha:changed?'f'.repeat(40):event.head_sha},merge_commit_sha:event.evaluated_sha}})},issues:{listComments:async()=>({data:[],headers:{}}),createComment:async()=>{assert.equal(marked,true);posts++;return {data:{id:5}};}}}};
  const action=()=>publishRetainedReport({github,manifest,origin,body,currentRun:20,onPostAttempt:()=>{marked=true;}});
  if(changed) {await assert.rejects(action(),/revision changed/);assert.equal(marked,false);assert.equal(posts,0);}
  else {await action();assert.equal(posts,1);}
 }
});

test('same-run recovery retry can reconcile older skipped POST while current publisher is pre-POST',async()=>{
 const {executionBinding,guardRetainedRecoveryHistory}=require('../verifier_pending_execution.js');
 const {github,data}=fixture(d=>{
  d.job.steps.find(step=>step.name==='Run LLM evaluation').conclusion='skipped';
  d.job.steps.push({...step('Publish retained revalidation through verifier lifecycle',43,'10','11'),conclusion:'skipped'});
 });
 const prior=structuredClone(data.run);
 const latest={...prior,run_attempt:2,status:'in_progress',conclusion:null};
 const oldJob=structuredClone(data.job);
 const currentJob={...structuredClone(oldJob),id:13,run_attempt:2,status:'in_progress'};
 Object.assign(currentJob.steps.at(-1),{status:'in_progress',conclusion:null,completed_at:null});
 github.rest.actions.getWorkflowRun=async()=>({data:latest});
 github.rest.actions.getWorkflowRunAttempt=async p=>({data:p.attempt_number===1?prior:latest});
 github.rest.actions.listJobsForWorkflowRunAttempt=async p=>({data:{total_count:1,jobs:[p.attempt_number===1?oldJob:currentJob]},headers:{}});
 const old=comment(10,{execution_binding:{...executionBinding('evaluate'),retained_revalidation:true},retained_revalidation:{schema:'retained-revalidation/v1',recovery_key:'key'}});
 const result=await guardRetainedRecoveryHistory({github,event,assessment,comments:[old],sourceRun:1,currentRun:10,currentAttempt:2,recoveryKey:'key',currentExecution:{run_id:'10',run_attempt:'2',repo:event.repo,workflow_ref:`${event.repo}/.github/workflows/agents-verifier.yml@main`,phase:'pre_publication'}});
 assert.equal(result,'ready');
});

test('confirmed admitted POST with incomplete lifecycle can finish without model replay',()=>{
 const args={event,assessment,sourceRun:1,currentRun:20,recoveryKey:'key'};
 const retained={schema:'retained-revalidation/v1',recovery_key:'key',provider_generation_performed:false};
 const pending=comment(10,{retained_revalidation:retained});
 const row=JSON.parse(pending.body.match(/ (\{.*\}) -->/)[1]);
 Object.assign(row,{schema:'verifier-corpus-decision/v1',verdict:'PASS',provider_verdicts:['PASS'],ci_failed:false,result_admission:{schema:'verifier-result-admission/v1',mode:'evaluate',payload_sha256:'a'.repeat(64),execution_receipt_sha256:'b'.repeat(64)}});delete row.status;
 const complete={...pending,body:`<!-- verifier-corpus-decision/v1 ${JSON.stringify(row)} -->`};
 const incomplete=comment(10,{status:'incomplete',retry_kind:'uncertain_execution',retryable:false,failure_cause:'retained_revalidation_publication_uncertain',retained_revalidation:{...retained,publication_effect:'uncertain'}});
 const history=[pending,complete,incomplete],before=JSON.stringify(history);
 assert.equal(guardRecoveryHistory({...args,comments:history}),'ready');
 assert.throws(()=>guardRecoveryHistory({...args,comments:[pending,incomplete]}),/superseded/);
 const fresh={...complete,body:complete.body.replace('"run_id":"10"','"run_id":"21"')};
 assert.equal(guardRecoveryHistory({...args,currentRun:22,comments:[...history,fresh]}),'duplicate');
 assert.equal(JSON.stringify(history),before);
});

test('V2 retained identity supports skipped publication but holds unknown write and forged identity',async()=>{
 const {executionBinding,guardRetainedRecoveryHistory,reconcilePendingExecution}=require('../verifier_pending_execution.js');
 const {digest}=require('../verification_event.js');
 const selector={run_id:1,run_attempt:1,artifact_id:30};
 const proof={schema:'retained-revalidation/v2',recovery_key:digest({schema:'retained-revalidation-key/v1',event_id:event.event_id,assessment,selector}),source_run_id:'1',source_run_attempt:'1',artifact_id:30,provider_generation_performed:false};
 for(const published of [false,true]) {
  const {github}=fixture(d=>{d.job.steps.find(s=>s.name==='Run LLM evaluation').conclusion='skipped';d.job.steps.push({...step('Publish retained revalidation through verifier lifecycle',43,'10','11'),conclusion:published?'success':'skipped'});});
  const input=comment(10,{execution_binding:{...executionBinding('evaluate'),retained_revalidation:true},retained_revalidation:proof});
  const args={github,event,assessment,comments:[input],sourceRun:1,currentRun:20,recoveryKey:proof.recovery_key,observations:[]};
  if(published) await assert.rejects(guardRetainedRecoveryHistory(args),/active or uncertain/);
  else {assert.equal(await guardRetainedRecoveryHistory(args),'ready');assert.equal(args.observations[0].publication_conclusion,'skipped');}
  for(const change of [p=>p.recovery_key='f'.repeat(64),p=>p.source_run_attempt='2',p=>p.provider_generation_performed=true,p=>p.schema='retained-revalidation/v3']) {
   const wrong=structuredClone(proof);change(wrong);
   const state={schema:'verifier-event-state/v1',status:'pending',repo:event.repo,pr:event.pr,head_sha:event.head_sha,evaluated_sha:event.evaluated_sha,run_id:'10',run_attempt:'1',verification_event:event,assessment_identity:assessment,execution_binding:{...executionBinding('evaluate'),retained_revalidation:true},retained_revalidation:wrong};
   assert.equal((await reconcilePendingExecution({github,event,assessment,state})).failure_cause,'recovery_identity_unavailable');
  }
 }
});

test('V2 lost acknowledged publication deduplicates without repeating generation or POST',async()=>{
 const {digest}=require('../verification_event.js');
 const selector={run_id:1,run_attempt:1,artifact_id:30};
 const proof={schema:'retained-revalidation/v2',recovery_key:digest({schema:'retained-revalidation-key/v1',event_id:event.event_id,assessment,selector}),source_run_id:'1',source_run_attempt:'1',artifact_id:30,provider_generation_performed:false};
 const pending=comment(10,{retained_revalidation:proof});
 const row=JSON.parse(pending.body.match(/ (\{.*\}) -->/)[1]);
 Object.assign(row,{schema:'verifier-corpus-decision/v1',verdict:'NON_PASS',provider_verdicts:['FAIL'],ci_failed:false,result_admission:{schema:'verifier-result-admission/v1',mode:'evaluate',payload_sha256:'a'.repeat(64),execution_receipt_sha256:'b'.repeat(64)}});delete row.status;
 const complete={...pending,body:`<!-- verifier-corpus-decision/v1 ${JSON.stringify(row)} -->`};
 const unknown=comment(10,{status:'incomplete',retry_kind:'uncertain_execution',retryable:false,failure_cause:'retained_revalidation_publication_uncertain',retained_revalidation:{...proof,publication_effect:'uncertain'}});
 assert.equal(guardRecoveryHistory({event,assessment,comments:[pending,complete,unknown],sourceRun:1,currentRun:20,recoveryKey:proof.recovery_key}),'ready');
 assert.throws(()=>guardRecoveryHistory({event,assessment,comments:[pending,unknown],sourceRun:1,currentRun:20,recoveryKey:proof.recovery_key}),/superseded/);
});

test('no-selector ordinary evaluation cannot replay provider after retained no-POST recovery',()=>{
 const {guardExistingEvent,digest}=require('../verification_event.js');
 const original=comment(10,{status:'incomplete',retry_kind:'recover_existing_evaluation',retryable:false,failure_cause:'retained_provider_evaluation'});
 for(const schema of ['retained-revalidation/v1','retained-revalidation/v2']) {
  const selector={run_id:10,run_attempt:1,artifact_id:30};
  const proof={schema,recovery_key:digest({schema:'retained-revalidation-key/v1',event_id:event.event_id,assessment,selector}),source_run_id:'10',source_run_attempt:'1',artifact_id:30,provider_generation_performed:false,publication_effect:'none'};
  const stopped=comment(20,{status:'incomplete',retry_kind:'known_no_evaluation',retryable:true,failure_cause:'retained_revalidation_before_publication',retained_revalidation:proof});
  assert.throws(()=>guardExistingEvent(event,[original,stopped],assessment),/recover retained execution/);
  const pending=comment(20,{execution_binding:{...require('../verifier_pending_execution.js').executionBinding('evaluate'),retained_revalidation:true},retained_revalidation:proof});
  assert.throws(()=>guardExistingEvent(event,[original,pending],assessment),error=>error.code!=='VERIFIER_PENDING_EXECUTION' && /recover retained execution/.test(error.message));
 }
 const ordinary=comment(20,{status:'incomplete',retry_kind:'known_no_evaluation',retryable:true,failure_cause:'evaluator_step_not_invoked'});
 assert.equal(guardExistingEvent(event,[ordinary],assessment),'retry');
});

test('audited no-judge recovery never opens a collector for another event or reviewer', async () => {
 const {recoverAuditedNoJudgeAttempt} = require('../verifier_pending_execution.js');
 const github = new Proxy({}, {get() { throw new Error('unexpected native API read'); }});
 const auditEvent = {
  repo:'stranske/manager-diagnostics', pr:'10',
  event_id:'c224be238cdd04e26bdcf09414d569c03d48b2aef2fa3bc03e635eed560c0e20',
 };
 assert.equal(await recoverAuditedNoJudgeAttempt({github,event,assessment,comments:[]}), null);
 assert.equal(await recoverAuditedNoJudgeAttempt({
  github,event:auditEvent,assessment:assessmentIdentity({mode:'compare',model:'different-model'}),comments:[],
 }), null);
 await assert.rejects(recoverAuditedNoJudgeAttempt({
  github,event:auditEvent,assessment:assessmentIdentity({mode:'compare'}),comments:[],
 }), /expected authenticated history/);
});

test('audited PR 10 archive proves zero judge invocations and rejects changed evidence', {
 skip:!process.env.VERIFIER_PR10_ARCHIVE,
}, () => {
 const {readRetainedArchive,verifyAuditedNoJudgeArchive} = require('../verifier_pending_execution.js');
 const bytes = fs.readFileSync(process.env.VERIFIER_PR10_ARCHIVE);
 const manifest = JSON.parse(readRetainedArchive(bytes).get('verification-event-manifest.json'));
 const {verification_event: subject,assessment_identity: compare,execution_binding: binding} = manifest;
 const origin = {
  schema:'workflows-retained-origin/v1',repository:subject.repo,source_run_id:'51610538841',source_run_attempt:'1',
  source_run_head_sha:subject.evaluated_sha,workflow_path:binding.workflow_path,artifact_id:17778530848,
  archive_sha256:sha(bytes),archive_bytes:bytes.length,
  reusable_sha:'958b19e556d2f508ed3bc42d0c0f46a724430cf9',
  helper_sha:'958b19e556d2f508ed3bc42d0c0f46a724430cf9',
  validator_sha256:'45d26e02e9956471b279bf2b905d5f4e3c87c3f6c772650e37c08268c123ea28',
  verification_event:subject,assessment_identity:compare,
 };
 const proof = verifyAuditedNoJudgeArchive(origin,bytes,subject,compare);
 assert.equal(proof.compare_judge_generation_performed,false);
 assert.equal(proof.comparison_sha256,'659ff26fd37eb0f5120e4feb1e179685de6493143cb1860f5a26e467493240e1');
 assert.throws(() => verifyAuditedNoJudgeArchive({...origin,source_run_attempt:'2'},bytes,subject,compare),/origin/);
 const changed = Buffer.from(bytes);
 changed[0] ^= 1;
 assert.throws(() => verifyAuditedNoJudgeArchive({...origin,archive_sha256:sha(changed)},changed,subject,compare),/origin/);
});
