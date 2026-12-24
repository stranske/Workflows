'use strict';

const { canonical, digest, validateEvent, sameAssessment, parseRecoverySelector, completedEvent, inputRepairMarker } = require('./verification_event.js');
const { createTokenAwareRetry } = require('./github-api-with-retry.js');

function executionBinding(mode) {
  if (!['evaluate','compare'].includes(mode)) throw new Error('Unsupported verifier execution mode');
  return {schema:'verifier-execution-binding/v1',workflow_path:'.github/workflows/agents-verifier.yml',
    job_name:'Run post-merge verifier',pending_step:'Record verification event pending',
    evaluator_step:mode === 'evaluate' ? 'Run LLM evaluation' : 'Run multi-provider comparison'};
}

async function reconcilePendingExecution({github,event,assessment,state,maxPages = 10,currentExecution = null}) {
  const unknown = reason => ({retry_kind:'uncertain_execution',retryable:false,failure_cause:reason,
    existing_execution:{repo:event.repo,run_id:String(state?.run_id || ''),run_attempt:String(state?.run_attempt || '')}});
  try {
    const actual = validateEvent(state.verification_event);
    const retained = state.execution_binding?.retained_revalidation === true;
    const binding = {...executionBinding(assessment.mode), ...(retained ? {retained_revalidation:true} : {})};
    if(retained) {
      const proof=state.retained_revalidation;
      if(!proof?.recovery_key || !['retained-revalidation/v1','retained-revalidation/v2'].includes(proof.schema)) return unknown('recovery_identity_unavailable');
      if(proof.schema==='retained-revalidation/v2') {
        const selector={run_id:Number(proof.source_run_id),run_attempt:Number(proof.source_run_attempt),artifact_id:proof.artifact_id};
        if(proof.provider_generation_performed!==false
            || !Object.values(selector).every(value=>Number.isSafeInteger(value)&&value>0)
            || String(selector.run_id)!==proof.source_run_id || String(selector.run_attempt)!==proof.source_run_attempt
            || proof.recovery_key!==digest({schema:'retained-revalidation-key/v1',event_id:event.event_id,assessment,selector})) return unknown('recovery_identity_unavailable');
      }
    }
    if (state.schema !== 'verifier-event-state/v1' || state.status !== 'pending'
        || actual.event_id !== event.event_id || !sameAssessment(state.assessment_identity,assessment)
        || ['repo','pr','head_sha','evaluated_sha'].some(key => state[key] !== event[key])
        || !state.execution_binding || digest(state.execution_binding) !== digest(binding)) return unknown('pending_execution_binding_unavailable');
    const runId = Number(state.run_id), attempt = Number(state.run_attempt);
    if (![runId,attempt].every(value => Number.isSafeInteger(value) && value > 0)
        || String(runId) !== String(state.run_id) || String(attempt) !== String(state.run_attempt)) return unknown('pending_run_identity_invalid');
    const [owner,repo] = event.repo.split('/');
    const { withRetry } = await createTokenAwareRetry({github,
      task:'verifier',capabilities:['read-repo'],minRemaining:50});
    const retryOptions = {maxRetries:2,initialDelay:250,maxDelay:1000};
    const readLatest = async () => (await withRetry(client => client.rest.actions.getWorkflowRun({
      owner,repo,run_id:runId,request:{timeout:15000}}),retryOptions)).data;
    const readAttempt = async number => (await withRetry(client => client.rest.actions.getWorkflowRunAttempt({
      owner,repo,run_id:runId,attempt_number:number,request:{timeout:15000}}),retryOptions)).data;
    const boundRun = run => run?.id === runId && Number.isSafeInteger(run.run_attempt)
      && run.run_attempt > 0 && run.path === binding.workflow_path && /^[0-9a-f]{40}$/.test(run.head_sha || '')
      && ['workflow_dispatch','pull_request_target'].includes(run.event)
      && String(run.repository?.full_name || '').toLowerCase() === event.repo
      && String(run.head_repository?.full_name || '').toLowerCase() === event.repo;
    const runIdentity = run => digest({id:run.id,run_attempt:run.run_attempt,status:run.status,
      conclusion:run.conclusion,head_sha:run.head_sha,path:run.path,event:run.event,
      repository:String(run.repository?.full_name || '').toLowerCase(),
      head_repository:String(run.head_repository?.full_name || '').toLowerCase()});
    const isCurrentCollection = number => String(currentExecution?.run_id || '') === String(runId)
      && String(currentExecution?.run_attempt || '') === String(number)
      && String(currentExecution?.repo || '').toLowerCase() === event.repo
      && typeof currentExecution?.workflow_ref === 'string'
      && currentExecution.workflow_ref.toLowerCase().startsWith(`${event.repo}/${binding.workflow_path}@`)
      && currentExecution.workflow_ref.split('@')[1]?.length > 0;
    const latest = await readLatest();
    if (!boundRun(latest) || latest.run_attempt < attempt || latest.run_attempt - attempt >= 10
        || (latest.status !== 'completed' && !(latest.status === 'in_progress' && isCurrentCollection(latest.run_attempt)))) {
      return unknown('prior_run_active_changed_or_unbound');
    }
    let remainingPages = Math.min(maxPages,10);
    const observations = [];
    for (let number=attempt;number<=latest.run_attempt;number+=1) {
      const current = latest.status === 'in_progress' && number > attempt
        && number === latest.run_attempt && isCurrentCollection(number);
      const run = await readAttempt(number);
      if (!boundRun(run) || run.run_attempt !== number || run.head_sha !== latest.head_sha
          || (run.status !== 'completed' && !(current && run.status === 'in_progress'))) {
        return unknown('prior_attempt_active_changed_or_unbound');
      }
      const jobs = [], ids = new Set();
      let total, complete = false;
      for (let page=1;remainingPages>0;page+=1) {
        remainingPages-=1;
        const response = await withRetry(client => client.rest.actions.listJobsForWorkflowRunAttempt({owner,repo,
          run_id:runId,attempt_number:number,per_page:100,page,request:{timeout:15000}}),retryOptions);
        if (!Array.isArray(response?.data?.jobs) || !Number.isSafeInteger(response.data.total_count)
            || response.data.total_count < 0 || (total !== undefined && total !== response.data.total_count)) return unknown('prior_attempt_jobs_incomplete');
        total = response.data.total_count;
        for (const job of response.data.jobs) {
          if (!Number.isSafeInteger(job?.id) || job.id < 1 || ids.has(job.id)
              || job.run_id !== runId || job.run_attempt !== number || job.head_sha !== run.head_sha) return unknown('prior_attempt_job_identity_mismatch');
          ids.add(job.id);jobs.push(job);
        }
        const hasNext = Boolean(response.headers?.link?.includes('rel="next"'));
        if (jobs.length === total && !hasNext) {complete=true;break;}
        if (!response.data.jobs.length || jobs.length >= total) return unknown('prior_attempt_jobs_incomplete');
      }
      if (!complete) return unknown('prior_attempt_jobs_incomplete');
      const candidates = jobs.filter(job => job.name === binding.job_name || job.name.endsWith(` / ${binding.job_name}`));
      if (candidates.length !== 1) return unknown('prior_verifier_job_ambiguous');
      const job = candidates[0];
      if (!Array.isArray(job.steps) || (!current && job.status !== 'completed')) return unknown('prior_verifier_job_incomplete');
      const pending = job.steps.filter(step => step.name === binding.pending_step);
      const evaluator = job.steps.filter(step => step.name === binding.evaluator_step);
      if (number === attempt && (pending.length !== 1 || pending[0].status !== 'completed'
          || pending[0].conclusion !== 'success' || !Number.isSafeInteger(pending[0].number)
          || pending[0].number < 1)) return unknown('prior_evaluator_step_evidence_unavailable');
      if (!current && (evaluator.length !== 1 || !Number.isSafeInteger(evaluator[0].number)
          || evaluator[0].number < 1 || (number === attempt && evaluator[0].number <= pending[0].number))) {
        return unknown('prior_evaluator_step_evidence_unavailable');
      }
      const allEvaluatorSteps = jobs.flatMap(item => Array.isArray(item.steps) ? item.steps : [])
        .filter(step => (retained ? ['Run LLM evaluation','Run multi-provider comparison','Run verifier (checkbox mode)','Shadow candidate verifier judges (recorded only; never posted, never counted)'] : ['Run LLM evaluation','Run multi-provider comparison']).includes(step.name));
      const notStarted = step => step.status === 'completed' && step.conclusion === 'skipped'
        || current && ['queued','pending'].includes(step.status) && step.conclusion == null
          && step.started_at == null && step.completed_at == null;
      if (allEvaluatorSteps.some(step => !notStarted(step))) {
        const result = unknown('prior_evaluator_started_collect_existing_outputs');
        result.existing_execution.run_attempt = String(number);
        result.existing_execution.run_url = `https://github.com/${event.repo}/actions/runs/${runId}/attempts/${number}`;
        result.existing_execution.output_names = assessment.mode === 'evaluate'
          ? ['evaluation.json','evaluation-execution.json'] : ['comparison.json'];
        return result;
      }
      let publication;
      if(retained) {
        const publishers=job.steps.filter(step=>step.name==='Publish retained revalidation through verifier lifecycle');
        const ownPrePost=current && currentExecution?.phase==='pre_publication'
          && publishers[0]?.status==='in_progress' && publishers[0].conclusion==null;
        if(publishers.length!==1 || !Number.isSafeInteger(publishers[0].number)
            || !evaluator[0] || publishers[0].number<=evaluator[0].number
            || !(notStarted(publishers[0]) || ownPrePost)) return unknown('prior_recovery_publication_may_have_started');
        publication=publishers[0];
      }
      observations.push({run,jobs,job,pending,evaluator,current,publication});
    }
    for (const item of observations) {
      const refreshed = await readAttempt(item.run.run_attempt);
      if (!boundRun(refreshed) || runIdentity(refreshed) !== runIdentity(item.run)) {
        return unknown('prior_run_changed_during_reconciliation');
      }
    }
    const refreshedLatest = await readLatest();
    if (!boundRun(refreshedLatest) || runIdentity(refreshedLatest) !== runIdentity(latest)) {
      return unknown('prior_run_changed_during_reconciliation');
    }
    const {run,jobs,job,pending,evaluator} = observations[0];
    const proof = {schema:'verifier-no-evaluation-proof/v1',repo:event.repo,event_id:event.event_id,
      assessment_identity:assessment,run_id:String(runId),run_attempt:String(attempt),run_head_sha:run.head_sha,
      workflow_path:binding.workflow_path,job_id:job.id,pending_step_number:pending[0].number,
      evaluator_step_number:evaluator[0].number,evaluator_step:binding.evaluator_step,conclusion:'skipped',
      source:'actions.listJobsForWorkflowRunAttempt',jobs_sha256:digest(jobs),
      latest_run_attempt:String(latest.run_attempt),
      subsequent_attempts:observations.slice(1).map(item => ({run_attempt:String(item.run.run_attempt),
        run_head_sha:item.run.head_sha,workflow_path:binding.workflow_path,job_id:item.job.id,
        ...(item.current ? {current_execution:true} : {evaluator_step_number:item.evaluator[0].number,
          evaluator_step:binding.evaluator_step,conclusion:'skipped'}),jobs_sha256:digest(item.jobs)}))};
    if(retained) Object.assign(proof,{recovery_key:state.retained_revalidation.recovery_key,publication_step:'Publish retained revalidation through verifier lifecycle',publication_conclusion:'skipped',publication_step_number:observations[0].publication.number});
    return {retry_kind:'known_no_evaluation',retryable:true,failure_cause:'authoritative_evaluator_step_skipped',proof};
  } catch { return unknown('prior_execution_reconciliation_unavailable'); }
}


// Recovery accepts selectors only. Every authority-bearing field below comes
// from authenticated Actions APIs, not the caller or the retained JSON itself.
async function acquireRetainedExecution({github,event,assessment,selector,currentRun,maxBytes=8388608,directory='.',pullRequestTargetOrigin=false}) {
  const {createHash} = require('crypto');
  const fs = require('fs');
  const path = require('path');
  const selected = parseRecoverySelector(typeof selector === 'string' ? selector : JSON.stringify(selector));
  if (!selected || !Number.isSafeInteger(currentRun) || currentRun <= selected.run_id) throw new Error('Recovery source must precede current execution');
  validateEvent(event);
  const binding = executionBinding(assessment.mode);
  const [owner,repo] = event.repo.split('/');
  const {withRetry} = await createTokenAwareRetry({github,task:'verifier',capabilities:['read-repo'],minRemaining:50});
  const opts = {maxRetries:2,initialDelay:250,maxDelay:1000};
  const read = async fn => (await withRetry(fn,opts)).data;
  const latest = await read(client=>client.rest.actions.getWorkflowRun({owner,repo,run_id:selected.run_id,request:{timeout:15000}}));
  if(latest.run_attempt!==selected.run_attempt || latest.status!=='completed') throw new Error('Retained source has a newer or active attempt');
  const run = await read(client => client.rest.actions.getWorkflowRunAttempt({owner,repo,run_id:selected.run_id,attempt_number:selected.run_attempt,request:{timeout:15000}}));
  const canonicalOrigins = new Map();
  const canonicalCommit = async (repository, commit) => {
    const [sourceOwner,sourceRepo]=repository.split('/');
    let canonical=canonicalOrigins.get(repository);
    if(!canonical) {
      const metadata=await read(client=>client.rest.repos.get({owner:sourceOwner,repo:sourceRepo,request:{timeout:15000}}));
      if(String(metadata.full_name).toLowerCase()!==repository.toLowerCase() || typeof metadata.default_branch!=='string' || !metadata.default_branch) throw new Error('Canonical source repository origin unavailable');
      const head=await read(client=>client.rest.repos.getCommit({owner:sourceOwner,repo:sourceRepo,ref:metadata.default_branch,request:{timeout:15000}}));
      if(!/^[0-9a-f]{40}$/.test(head.sha || '')) throw new Error('Canonical source revision unavailable');
      canonical={branch:metadata.default_branch,sha:head.sha};canonicalOrigins.set(repository,canonical);
    }
    const comparison=await read(client=>client.rest.repos.compareCommitsWithBasehead({owner:sourceOwner,repo:sourceRepo,basehead:`${commit}...${canonical.sha}`,request:{timeout:15000}}));
    if(!['ahead','identical'].includes(comparison.status) || comparison.base_commit?.sha!==commit || comparison.merge_base_commit?.sha!==commit) throw new Error('Retained helper/workflow revision is not canonical merged source');
    return canonical;
  };
  const boundRepo = value => String(value?.full_name || '').toLowerCase() === event.repo;
  if (run.id !== selected.run_id || run.run_attempt !== selected.run_attempt || run.status !== 'completed'
      || run.path !== binding.workflow_path
      || !['workflow_dispatch','pull_request_target'].includes(run.event)
      || !boundRepo(run.repository) || !boundRepo(run.head_repository)
      || run.repository.id !== run.head_repository.id || !/^[0-9a-f]{40}$/.test(run.head_sha || '')) throw new Error('Retained source run is not an exact trusted completed attempt');
  let callerOrigin;
  if(pullRequestTargetOrigin && run.event==='pull_request_target') {
    // This event executes trusted base-branch workflow code, but the API reports the PR head.
    // Restrict this opt-in witness to the same-repo default base and exact post-merge subject.
    // The canonical evaluated merge is an origin witness, not a claim about the executed caller SHA.
    // https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target
    const pull=await read(client=>client.rest.pulls.get({owner,repo,pull_number:Number(event.pr),request:{timeout:15000}}));
    const metadata=await read(client=>client.rest.repos.get({owner,repo,request:{timeout:15000}}));
    if(pull.merged!==true || pull.head?.sha!==run.head_sha || event.head_sha!==run.head_sha || pull.merge_commit_sha!==event.evaluated_sha
        || String(metadata.full_name).toLowerCase()!==event.repo || typeof metadata.default_branch!=='string'
        || String(pull.base?.repo?.full_name).toLowerCase()!==event.repo || pull.base?.ref!==metadata.default_branch
        || !(Date.parse(run.created_at)>=Date.parse(pull.merged_at))) throw new Error('Retained pull_request_target run is not this merged pull request post-merge verification');
    callerOrigin=await canonicalCommit(event.repo,pull.merge_commit_sha);
  } else callerOrigin=await canonicalCommit(event.repo,run.head_sha);
  const references = (run.referenced_workflows || []).filter(row => row.path?.startsWith('stranske/Workflows/.github/workflows/reusable-agents-verifier.yml@'));
  if (references.length !== 1 || !/^[0-9a-f]{40}$/.test(references[0].sha || '')) throw new Error('Retained reusable workflow origin unavailable');
  const jobs = [], ids = new Set();
  let total, complete=false;
  for(let page=1;page<=10;page++) {
    const response = await withRetry(client => client.rest.actions.listJobsForWorkflowRunAttempt({owner,repo,run_id:selected.run_id,attempt_number:selected.run_attempt,per_page:100,page,request:{timeout:15000}}),opts);
    if (!Array.isArray(response.data?.jobs) || !Number.isSafeInteger(response.data.total_count)
        || (total !== undefined && total !== response.data.total_count)) throw new Error('Retained job inventory incomplete');
    total=response.data.total_count;
    for(const job of response.data.jobs) {
      if(ids.has(job.id) || job.run_id !== run.id || job.run_attempt !== selected.run_attempt || job.head_sha !== run.head_sha) throw new Error('Retained job identity mismatch');
      ids.add(job.id); jobs.push(job);
    }
    if(jobs.length===total && !response.headers?.link?.includes('rel="next"')) {complete=true;break;}
    if(!response.data.jobs.length || jobs.length>=total) throw new Error('Retained job inventory incomplete');
  }
  const candidates=jobs.filter(job=>job.name===binding.job_name || job.name.endsWith(` / ${binding.job_name}`));
  if(!complete || candidates.length!==1 || candidates[0].status!=='completed') throw new Error('Retained verifier job ambiguous');
  const job=candidates[0];
  const one = name => {const rows=(job.steps || []).filter(step=>step.name===name);if(rows.length!==1 || rows[0].status!=='completed' || rows[0].conclusion!=='success') throw new Error(`Retained step unproven: ${name}`);return rows[0];};
  const checkout=one('Checkout Workflows scripts'), pending=one(binding.pending_step), evaluator=one(binding.evaluator_step);
  const upload=one(assessment.mode==='evaluate'?'Retain evaluation execution evidence':'Upload comparison artifacts');
  if(![checkout,pending,evaluator,upload].every(step=>Number.isSafeInteger(step.number) && step.number>0 && Number.isFinite(Date.parse(step.started_at)) && Number.isFinite(Date.parse(step.completed_at)))) throw new Error('Retained step identity/timestamps unavailable');
  if(!(checkout.number<pending.number && pending.number<evaluator.number && evaluator.number<upload.number)) throw new Error('Retained execution ordering mismatch');
  const artifact=await read(client=>client.rest.actions.getArtifact({owner,repo,artifact_id:selected.artifact_id,request:{timeout:15000}}));
  const stem=assessment.mode==='evaluate'?'evaluation':'comparison';
  const created=Date.parse(artifact.created_at);
  if(artifact.id!==selected.artifact_id || artifact.name!==`${stem}-results-${run.id}` || artifact.expired!==false
      || !Number.isSafeInteger(artifact.size_in_bytes) || artifact.size_in_bytes<1 || artifact.size_in_bytes>maxBytes
      || !/^sha256:[0-9a-f]{64}$/.test(artifact.digest || '')
      || artifact.workflow_run?.id!==run.id || artifact.workflow_run.head_sha!==run.head_sha
      || artifact.workflow_run.repository_id!==run.repository.id || artifact.workflow_run.head_repository_id!==run.repository.id
      || !Number.isFinite(created) || created<Date.parse(upload.started_at) || created>Date.parse(upload.completed_at)) throw new Error('Retained artifact attempt/origin/size unproven');
  // Legacy receipts did not record the helper checkout SHA. Recover only the
  // exact checkout step's authenticated log window; never infer it from main.
  const logResponse=await read(client=>client.rest.actions.downloadJobLogsForWorkflowRun({owner,repo,job_id:job.id,request:{timeout:15000}}));
  const log=Buffer.isBuffer(logResponse)?logResponse.toString('utf8'):typeof logResponse==='string'?logResponse:Buffer.from(logResponse).toString('utf8');
  if(Buffer.byteLength(log)>16777216) throw new Error('Retained checkout log exceeds transport bound');
  const lines=log.split(/\r?\n/).filter(line=>{const stamp=Date.parse(line.slice(0,line.indexOf(' ')));return stamp>=Date.parse(checkout.started_at) && stamp<Date.parse(checkout.completed_at)+1000;}).join('\n');
  if(!lines.includes('repository: stranske/Workflows') || !lines.includes('path: .workflows-lib')) throw new Error('Retained helper checkout origin unproven');
  const hashes=[...lines.matchAll(/git log -1 --format=%H\r?\n[^\n]*?\s([0-9a-f]{40})\s*(?:\n|$)/g)].map(match=>match[1]);
  if(hashes.length!==1) throw new Error('Retained helper revision ambiguous');
  const helperSha=hashes[0];
  const helperOrigin=await canonicalCommit('stranske/Workflows',helperSha);
  if(helperSha!==references[0].sha) await canonicalCommit('stranske/Workflows',references[0].sha);
  const source=await read(client=>client.rest.repos.getContent({owner:'stranske',repo:'Workflows',path:'scripts/langchain/pr_verifier.py',ref:helperSha,request:{timeout:15000}}));
  if(source.encoding!=='base64' || typeof source.content!=='string' || Buffer.byteLength(source.content)>2796204) throw new Error('Retained helper validator source unavailable');
  const sourceHash=createHash('sha256').update(Buffer.from(source.content,'base64')).digest('hex');
  const archiveResponse=await read(client=>client.rest.actions.downloadArtifact({owner,repo,artifact_id:artifact.id,archive_format:'zip',request:{timeout:15000}}));
  const archive=Buffer.from(archiveResponse);
  const archiveHash=createHash('sha256').update(archive).digest('hex');
  if(archive.length>maxBytes || archiveHash!==artifact.digest.slice(7)) throw new Error('Retained artifact archive digest mismatch');
  const refreshed=await read(client=>client.rest.actions.getWorkflowRun({owner,repo,run_id:selected.run_id,request:{timeout:15000}}));
  if(refreshed.run_attempt!==latest.run_attempt || refreshed.status!=='completed' || refreshed.head_sha!==run.head_sha) throw new Error('Retained source changed during authentication');
  const proof={schema:'workflows-retained-origin/v1',repository:event.repo,current_run_id:String(currentRun),
    source_run_id:String(run.id),source_run_attempt:String(selected.run_attempt),source_run_head_sha:run.head_sha,
    workflow_path:binding.workflow_path,reusable_sha:references[0].sha,helper_sha:helperSha,validator_sha256:sourceHash,
    canonical_caller:callerOrigin,canonical_helpers:helperOrigin,
    job_id:job.id,job_inventory_sha256:digest(jobs),checkout_log_sha256:createHash('sha256').update(lines).digest('hex'),
    artifact_id:artifact.id,artifact_name:artifact.name,archive_sha256:archiveHash,archive_bytes:archive.length,
    verification_event:event,assessment_identity:assessment};
  fs.writeFileSync(path.join(directory,'verification-recovery-source.zip'),archive,{flag:'wx'});
  fs.writeFileSync(path.join(directory,'verification-recovery-origin.json'),JSON.stringify(proof,null,2)+'\n',{flag:'wx'});
  return proof;
}


function guardRecoveryHistory({event,assessment,comments,sourceRun,sourceAttempt=1,currentRun,currentAttempt=1,recoveryKey,reconciled=[]}) {
  validateEvent(event);
  const prefix=`https://github.com/${event.repo}/pull/${event.pr}#issuecomment-`;
  const candidates=[];
  for(const comment of comments) {
    if(!['github-actions','github-actions[bot]'].includes(comment.author)
        || !String(comment.url).toLowerCase().startsWith(prefix)) continue;
    if(comment.truncated && /<!-- (?:verifier-event-state\/v1|verifier-corpus-decision\/v1)/.test(String(comment.body))) {
      throw new Error('Recovery target has truncated authenticated assessment history');
    }
    for(const match of String(comment.body).matchAll(/<!-- (?:verifier-event-state\/v1|verifier-corpus-decision\/v1) (\{[^\n]+\}) -->/g)) {
      let row,actual;
      try {row=JSON.parse(match[1]);} catch {continue;}
      const sameSubject=['repo','pr','head_sha','evaluated_sha'].every(key=>String(row[key]).toLowerCase()===String(event[key]).toLowerCase());
      if(!sameSubject) continue;
      const run=Number(row.run_id), attempt=Number(row.run_attempt);
      const knownOlder=Number.isSafeInteger(run) && Number.isSafeInteger(attempt) && attempt>0
        && (run<sourceRun || (run===sourceRun && attempt<=sourceAttempt));
      if(knownOlder) continue;
      try {
        actual=validateEvent(row.verification_event);
        if(!Number.isSafeInteger(run) || run<1 || !Number.isSafeInteger(attempt) || attempt<1
            || !sameAssessment(row.assessment_identity,row.assessment_identity)
            || ['repo','pr','head_sha','evaluated_sha'].some(key=>actual[key]!==event[key])) throw new Error('Malformed target assessment');
      } catch {throw new Error('Recovery target has malformed authenticated assessment history');}
      if(run===currentRun && attempt===currentAttempt) continue;
      candidates.push({row,actual,comment});
    }
  }
  const identity=row=>`${row.run_id}:${row.run_attempt}`;
  const sameRecovery=row=>row.verification_event.event_id===event.event_id && sameAssessment(row.assessment_identity,assessment)
    && row.retained_revalidation?.recovery_key===recoveryKey;
  const noPost=row=>sameRecovery(row) && row.schema==='verifier-event-state/v1' && row.status==='incomplete'
    && row.retry_kind==='known_no_evaluation' && row.retryable===true
    && row.failure_cause==='retained_revalidation_before_publication'
    && row.retained_revalidation.provider_generation_performed===false
    && row.retained_revalidation.publication_effect==='none';
  const completeRecovery=entry=>sameRecovery(entry.row) && entry.row.schema==='verifier-corpus-decision/v1'
    && completedEvent(event,[entry.comment],assessment);
  const admitted=entry=>entry.row.result_admission?.schema==='verifier-result-admission/v1'
    && entry.row.result_admission.mode===assessment.mode
    && ['payload_sha256','execution_receipt_sha256'].every(key=>/^[0-9a-f]{64}$/.test(entry.row.result_admission[key] || ''))
    && entry.row.retained_revalidation.provider_generation_performed===false;
  // A positively observed admitted report settles a lost publication response.
  // If its lifecycle was left incomplete, a fresh revalidation may complete it;
  // unknown writes without such a report remain fenced below.
  const settled=new Set(candidates.filter(entry=>completeRecovery(entry) && admitted(entry)
    && candidates.some(({row})=>identity(row)===identity(entry.row) && row.status==='incomplete')
    && candidates.filter(({row})=>identity(row)===identity(entry.row) && row.status==='incomplete').every(({row})=>
      sameRecovery(row) && row.retry_kind==='uncertain_execution' && row.retryable===false
      && row.failure_cause==='retained_revalidation_publication_uncertain'
      && row.retained_revalidation.provider_generation_performed===false
      && row.retained_revalidation.publication_effect==='uncertain')).map(({row})=>identity(row)));
  const safe=new Set(candidates.filter(({row})=>noPost(row) && !candidates.some(({row:other})=>identity(other)===identity(row)
    && (other.verdict!==undefined || (other.status==='incomplete' && !noPost(other))))).map(({row})=>identity(row)));
  for(const proof of reconciled) {
    if(proof.schema==='verifier-no-evaluation-proof/v1' && proof.repo===event.repo && proof.event_id===event.event_id
        && sameAssessment(proof.assessment_identity,assessment) && proof.recovery_key===recoveryKey
        && proof.publication_conclusion==='skipped' && Number.isSafeInteger(proof.publication_step_number)
        && proof.publication_step_number>proof.evaluator_step_number) safe.add(identity(proof));
  }
  const newer=[];
  for(const {row,actual,comment} of candidates) {
      if(sameRecovery(row) && settled.has(identity(row))) continue;
      if(completeRecovery({row,actual,comment})
          && !candidates.some(entry=>identity(entry.row)===identity(row) && entry.row.status==='incomplete')) return 'duplicate';
      // A later assessment (including pending/incomplete) can change current
      // applicability. Never use a newer publication run to outvote that work.
      if(sameRecovery(row) && ['pending','incomplete'].includes(row.status) && safe.has(identity(row))) continue;
      newer.push(row);
  }
  if(newer.length) {
    const error=new Error('Retained recovery is superseded by a newer authenticated assessment');
    if(newer.every(row=>sameRecovery(row) && row.status==='pending')) {
      error.code='VERIFIER_RECOVERY_PENDING';
      error.pendingStates=[...new Map(newer.map(row=>[identity(row),row])).values()];
    }
    throw error;
  }
  return 'ready';
}


async function guardRetainedRecoveryHistory(options) {
  try {return guardRecoveryHistory(options);} catch(error) {
    if(error.code!=='VERIFIER_RECOVERY_PENDING') throw error;
    const reconciled=[];
    for(const state of error.pendingStates) {
      const result=await reconcilePendingExecution({...options,state});
      if(result.retry_kind!=='known_no_evaluation' || result.proof?.publication_conclusion!=='skipped') throw new Error('Prior recovery publication is active or uncertain; collect its existing result');
      reconciled.push(result.proof);
    }
    if(Array.isArray(options.observations)) options.observations.push(...reconciled);
    return guardRecoveryHistory({...options,reconciled});
  }
}


async function publishRetainedReport({github,manifest,origin,body,currentRun,currentAttempt=1,onPostAttempt=()=>{}}) {
  const {createHash}=require('crypto');
  const event=validateEvent(manifest.verification_event);
  if(origin.verification_event.event_id!==event.event_id || !sameAssessment(origin.assessment_identity,manifest.assessment_identity)) throw new Error('Recovery publication identity changed');
  const {withRetry}=await createTokenAwareRetry({github,task:'verifier',capabilities:['read-repo'],minRemaining:50});
  const opts={maxRetries:2,initialDelay:250,maxDelay:1000};
  const [owner,repo]=event.repo.split('/');
  const read=async fn=>(await withRetry(fn,opts)).data;
  const pull=await read(client=>client.rest.pulls.get({owner,repo,pull_number:Number(event.pr),request:{timeout:15000}}));
  if(pull.merged!==true || pull.head?.sha!==event.head_sha || pull.merge_commit_sha!==event.evaluated_sha) throw new Error('Recovery target revision changed before publication');
  for(const source of manifest.request.sources) {
    if(source.repository!==event.repo) throw new Error('Foreign recovery requirement source');
    const object=source.kind==='pull_request'?pull:source.kind==='issue'?await read(client=>client.rest.issues.get({owner,repo,issue_number:Number(source.number),request:{timeout:15000}})):null;
    if(!object || typeof object.body!=='string' || createHash('sha256').update(object.body).digest('hex')!==source.body_sha256) throw new Error('Recovery requirements changed before publication');
  }
  for(const required of manifest.material?.required_evidence || []) {
    if(required.kind!=='comment') continue; // Artifact IDs are immutable; retained member hashes stay bound to the event.
    const match=String(required.url).match(/^https:\/\/github\.com\/([^/]+)\/([^/]+)\/(?:pull|issues)\/([1-9]\d*)#(issuecomment-|discussion_r|pullrequestreview-)([1-9]\d*)$/);
    if(!match || `${match[1]}/${match[2]}`.toLowerCase()!==event.repo) throw new Error('Foreign recovery evidence selector');
    const id=Number(match[5]);
    const record=await read(client=>match[4]==='issuecomment-'?client.rest.issues.getComment({owner,repo,comment_id:id,request:{timeout:15000}})
      :match[4]==='discussion_r'?client.rest.pulls.getReviewComment({owner,repo,comment_id:id,request:{timeout:15000}})
      :client.rest.pulls.getReview({owner,repo,pull_number:Number(match[3]),review_id:id,request:{timeout:15000}}));
    if(typeof record.body!=='string' || createHash('sha256').update(record.body).digest('hex')!==required.body_sha256) throw new Error('Required recovery material changed before publication');
  }
  const comments=async()=>{
    const rows=[],ids=new Set();let complete=false;
    for(let page=1;page<=10;page++) {
      const response=await withRetry(client=>client.rest.issues.listComments({owner,repo,issue_number:Number(event.pr),per_page:100,page,request:{timeout:15000}}),opts);
      if(!Array.isArray(response.data)) throw new Error('Recovery publication history incomplete');
      for(const row of response.data) {
        if(ids.has(row.id) || typeof row.body!=='string') throw new Error('Recovery publication history ambiguous');
        ids.add(row.id);rows.push({author:row.user?.login,url:row.html_url,body:row.body,truncated:false});
      }
      if(!response.headers?.link?.includes('rel="next"')) {complete=true;break;}
    }
    if(!complete) throw new Error('Recovery publication history incomplete');
    return rows;
  };
  const check=rows=>guardRetainedRecoveryHistory({github,event,assessment:manifest.assessment_identity,comments:rows,
    sourceRun:Number(origin.source_run_id),sourceAttempt:Number(origin.source_run_attempt),currentRun,currentAttempt,recoveryKey:origin.recovery_key,
    currentExecution:{run_id:String(currentRun),run_attempt:String(currentAttempt),repo:event.repo,workflow_ref:process.env.GITHUB_WORKFLOW_REF || '',phase:'pre_publication'}});
  const alreadyPublished=rows=>rows.some(row=>['github-actions','github-actions[bot]'].includes(row.author) && row.body===body);
  const before=await comments();
  if(alreadyPublished(before) || await check(before)==='duplicate') return {published:true,duplicate:true};
  const markers=[...body.matchAll(/<!-- verifier-corpus-decision\/v1 (\{[^\n]+\}) -->/g)];
  if(markers.length!==1) throw new Error('Recovery report lacks one admitted terminal decision');
  const decision=JSON.parse(markers[0][1]);
  if(decision.retained_revalidation?.recovery_key!==origin.recovery_key || decision.verification_event?.event_id!==event.event_id
      || String(decision.run_id)!==String(currentRun)) throw new Error('Recovery report admission identity mismatch');
  try {
    // Consequential POST is once-only. Retry only reads, never an uncertain write.
    onPostAttempt();
    const response=await github.rest.issues.createComment({owner,repo,issue_number:Number(event.pr),body,request:{timeout:15000}});
    return {published:true,duplicate:false,comment_id:response.data.id};
  } catch(error) {
    const after=await comments();
    if(alreadyPublished(after) || await check(after)==='duplicate') return {published:true,duplicate:true,reconciled_after_uncertain_post:true};
    const uncertain=new Error('Recovery publication outcome uncertain; reconcile authenticated comment identity before retry');
    uncertain.code='VERIFIER_RECOVERY_PUBLICATION_UNCERTAIN';throw uncertain;
  }
}

const CRC_TABLE=(()=>{const table=new Uint32Array(256);for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xedb88320^(c>>>1):c>>>1;table[n]=c>>>0;}return table;})();
function crc32(bytes) {let c=0xffffffff;for(const byte of bytes)c=CRC_TABLE[(c^byte)&0xff]^(c>>>8);return (c^0xffffffff)>>>0;}

// Bounded, no-subprocess reader for the already digest-authenticated retained archive.
// Anything unusual (zip64, encryption, links, duplicate or nested names) is refused, not skipped.
function readRetainedArchive(archive,{maxEntries=80,maxBytes=33554432}={}) {
  const zlib=require('zlib');
  const fail=reason=>{throw new Error(`Retained archive inventory unsafe or incomplete: ${reason}`);};
  try {
    let eocd=-1;
    for(let at=archive.length-22;at>=Math.max(0,archive.length-65557);at--) if(archive.readUInt32LE(at)===0x06054b50){eocd=at;break;}
    if(eocd<0 || eocd+22+archive.readUInt16LE(eocd+20)!==archive.length) fail('end record');
    const total=archive.readUInt16LE(eocd+10),cdSize=archive.readUInt32LE(eocd+12),cdOffset=archive.readUInt32LE(eocd+16);
    if(archive.readUInt16LE(eocd+4)||archive.readUInt16LE(eocd+6)||archive.readUInt16LE(eocd+8)!==total
        || !total||total>maxEntries||total===0xffff||cdSize===0xffffffff||cdOffset===0xffffffff||cdOffset+cdSize!==eocd) fail('directory');
    const files=new Map();
    let at=cdOffset,expanded=0;
    for(let index=0;index<total;index++) {
      if(at+46>eocd || archive.readUInt32LE(at)!==0x02014b50) fail('entry header');
      const flags=archive.readUInt16LE(at+8),method=archive.readUInt16LE(at+10),crc=archive.readUInt32LE(at+16),
        packed=archive.readUInt32LE(at+20),size=archive.readUInt32LE(at+24),nameLength=archive.readUInt16LE(at+28),
        extraLength=archive.readUInt16LE(at+30),commentLength=archive.readUInt16LE(at+32),
        attributes=archive.readUInt32LE(at+38),offset=archive.readUInt32LE(at+42);
      const end=at+46+nameLength+extraLength+commentLength;
      if(end>eocd) fail('entry bounds');
      const name=archive.subarray(at+46,at+46+nameLength).toString('utf8');
      at=end;
      if((flags&1) || ![0,8].includes(method) || packed===0xffffffff || size===0xffffffff || !name || name.endsWith('/')
          || /[\\/\u0000]/.test(name) || name==='.' || name==='..'
          || ((attributes>>>16)&0o170000)===0o120000 || files.has(name)) fail(`member ${index}`);
      expanded+=size;
      if(expanded>maxBytes) fail('expanded size');
      if(offset+30>cdOffset || archive.readUInt32LE(offset)!==0x04034b50) fail('local header');
      const localLength=archive.readUInt16LE(offset+26),start=offset+30+localLength+archive.readUInt16LE(offset+28);
      if(archive.subarray(offset+30,offset+30+localLength).toString('utf8')!==name || start+packed>cdOffset) fail('local member');
      const data=archive.subarray(start,start+packed);
      let bytes;
      try {bytes=method===0?Buffer.from(data):zlib.inflateRawSync(data,{maxOutputLength:size+1});} catch {fail('compressed data');}
      if(bytes.length!==size || crc32(bytes)!==crc) fail('member integrity');
      files.set(name,bytes);
    }
    if(at!==eocd) fail('trailing directory');
    return files;
  } catch(error) {
    if(String(error.message).startsWith('Retained archive inventory')) throw error;
    return fail('malformed archive');
  }
}

// Audited legacy result: the pinned standard compare producer returned the
// no-clients diagnostic before the runner.run_single loop. This binds one
// immutable historical result, not a general exception for errored rows.
const PR10_NO_JUDGES = Object.freeze({
  repo:'stranske/manager-diagnostics',
  pr:'10',
  eventId:'c224be238cdd04e26bdcf09414d569c03d48b2aef2fa3bc03e635eed560c0e20',
  selector:Object.freeze({run_id:51610538841,run_attempt:1,artifact_id:17778530848}),
  revision:'958b19e556d2f508ed3bc42d0c0f46a724430cf9',
  validator:'45d26e02e9956471b279bf2b905d5f4e3c87c3f6c772650e37c08268c123ea28',
  archive:'862cf7879630ca963ad78390995b9cc870b57c5cc22b8e50b933ac65c2a8935c',
});
const DEFAULT_COMPARE = Object.freeze({mode:'compare',provider:'',model:'',model2:'',canonical:true});

function verifyAuditedNoJudgeArchive(origin, bytes, event, assessment) {
  const {createHash} = require('crypto');
  const sha = content => createHash('sha256').update(content).digest('hex');
  const audit = PR10_NO_JUDGES;
  if (event.repo !== audit.repo || event.pr !== audit.pr || validateEvent(event).event_id !== audit.eventId
      || !sameAssessment(assessment,DEFAULT_COMPARE) || origin.schema !== 'workflows-retained-origin/v1'
      || origin.repository !== audit.repo || origin.source_run_id !== String(audit.selector.run_id)
      || origin.source_run_attempt !== String(audit.selector.run_attempt) || origin.artifact_id !== audit.selector.artifact_id
      || origin.source_run_head_sha !== event.evaluated_sha || origin.workflow_path !== executionBinding('compare').workflow_path
      || origin.reusable_sha !== audit.revision || origin.helper_sha !== audit.revision
      || origin.validator_sha256 !== audit.validator || origin.archive_sha256 !== audit.archive
      || origin.archive_bytes !== bytes.length || sha(bytes) !== audit.archive
      || canonical(origin.verification_event) !== canonical(event)
      || !sameAssessment(origin.assessment_identity,assessment)) {
    throw new Error('Audited no-judge origin does not match the retained attempt');
  }
  const files = readRetainedArchive(bytes);
  const manifest = JSON.parse(files.get('verification-event-manifest.json'));
  const receipt = JSON.parse(files.get('comparison-execution.json'));
  const result = files.get('comparison.json');
  const rows = JSON.parse(result).results;
  const output = receipt.outputs?.['comparison.json'];
  if (canonical(manifest.verification_event) !== canonical(event)
      || !sameAssessment(manifest.assessment_identity,assessment)
      || receipt.schema !== 'workflows-verifier-comparison-execution/v1' || receipt.mode !== 'compare'
      || String(receipt.repository).toLowerCase() !== audit.repo || receipt.source_run_id !== origin.source_run_id
      || receipt.source_run_attempt !== origin.source_run_attempt || receipt.exit_code !== 0
      || receipt.status !== 'result_unavailable' || receipt.verdict !== 'UNVERIFIABLE_INPUT'
      || receipt.decision_available !== false || receipt.acceptance_authority !== false
      || output?.sha256 !== sha(result) || output.bytes !== result.length || rows?.length !== 1
      || rows[0].used_llm !== false || rows[0].model !== null || rows[0].provider_used !== null
      || rows[0].raw_content !== null || rows[0].verdict !== 'CONCERNS'
      || rows[0].error !== 'unverified: compare mode requires two cross-family verifier judges; available families: none.') {
    throw new Error('Audited no-judge archive does not prove a pre-invocation return');
  }
  return {schema:'verifier-audited-no-judge-recovery/v1',origin,compare_judge_generation_performed:false,
    comparison_sha256:output.sha256};
}

async function recoverAuditedNoJudgeAttempt({github,event,assessment,comments,currentRun,currentAttempt}) {
  const audit = PR10_NO_JUDGES;
  if (event.repo !== audit.repo || event.pr !== audit.pr || event.event_id !== audit.eventId
      || !sameAssessment(assessment,DEFAULT_COMPARE)) return null;
  const prefix = `https://github.com/${event.repo}/pull/${event.pr}#issuecomment-`;
  const sourceRecords = [];
  const recoveryPending = new Map();
  const recoveryAttempts = new Set();
  const recoveryKey = digest({schema:'retained-revalidation-key/v1',event_id:event.event_id,
    assessment,selector:audit.selector});
  for (const comment of comments) {
    if (!TRUSTED_AUTHORS.includes(comment.author) || !String(comment.url).toLowerCase().startsWith(prefix)) continue;
    const body = String(comment.body);
    for (const match of body.matchAll(/<!-- (verifier-event-state\/v1|verifier-corpus-decision\/v1) (\{[^\n]+\}) -->/g)) {
      const row = JSON.parse(match[2]);
      if (row.verification_event?.event_id !== event.event_id) continue;
      if (comment.truncated || canonical(row.verification_event) !== canonical(event)
          || ['repo','pr','head_sha','evaluated_sha'].some(key => row[key] !== event[key])) {
        throw new Error('Audited no-judge history is incomplete or inconsistent');
      }
      if (String(row.run_id) === String(audit.selector.run_id)) sourceRecords.push({row,type:match[1]});
      if (row.retained_revalidation?.recovery_key === recoveryKey) {
        const attempt = `${row.run_id}:${row.run_attempt}`;
        recoveryAttempts.add(attempt);
        if (row.status === 'pending') {
          if (recoveryPending.has(attempt)) throw new Error('Duplicate retained recovery pending marker');
          recoveryPending.set(attempt,row);
        }
      }
    }
  }
  const sourceBinding = executionBinding('compare');
  if (sourceRecords.length !== 2 || sourceRecords.some(({row,type}) =>
    type !== 'verifier-event-state/v1' || row.schema !== type || row.run_attempt !== '1'
    || !sameAssessment(row.assessment_identity,assessment) || row.retained_revalidation)
      || !sourceRecords.some(({row}) => row.status === 'pending'
        && canonical(row.execution_binding) === canonical(sourceBinding))
      || !sourceRecords.some(({row}) => row.status === 'incomplete'
        && row.retry_kind === 'uncertain_execution' && row.retryable === false
        && row.failure_cause === 'errored_or_contradictory_no_evaluation_payload')) {
    throw new Error('Audited no-judge attempt does not have the expected authenticated history');
  }

  const history = {event,assessment,comments,sourceRun:audit.selector.run_id,
    sourceAttempt:audit.selector.run_attempt,currentRun,currentAttempt,recoveryKey};
  if (recoveryAttempts.size !== recoveryPending.size) {
    throw new Error('Prior retained recovery lacks an authenticated pending marker');
  }
  const priorRecoveries = [];
  for (const state of recoveryPending.values()) {
    const result = await reconcilePendingExecution({github,event,assessment,state});
    if (result.retry_kind !== 'known_no_evaluation' || result.proof?.publication_conclusion !== 'skipped') {
      throw new Error('Prior retained recovery might have invoked a judge or published a result');
    }
    priorRecoveries.push(result.proof);
  }
  if (guardRecoveryHistory({...history,reconciled:priorRecoveries}) !== 'ready') return null;

  const fs = require('fs');
  const path = require('path');
  const directory = fs.mkdtempSync(path.join(require('os').tmpdir(),'audited-no-judge-'));
  try {
    const origin = await acquireRetainedExecution({github,event,assessment,selector:audit.selector,currentRun,directory});
    const bytes = fs.readFileSync(path.join(directory,'verification-recovery-source.zip'));
    return {...verifyAuditedNoJudgeArchive(origin,bytes,event,assessment),prior_recoveries:priorRecoveries};
  } finally {
    fs.rmSync(directory,{recursive:true,force:true});
  }
}

const REPAIR_MARKER=/<!-- verifier-input-repair\/v1 (\{[^\n]+\}) -->/g;
const TRUSTED_AUTHORS=['github-actions','github-actions[bot]'];
const BAD_RECEIPT_STATUS=['process_failed','retention_failed','output_truncated','invalid_output'];

// Provenance only. Authenticates one already-retained, nonretryable mixed result and appends
// the same marker the producer now emits; it creates no pending/incomplete/terminal state, so
// the original run stays the latest canonical attempt. It grants no verdict, acceptance or retry.
async function publishInputRepairProvenance({github,owner,repo,prNumber,assessment,selector,currentRun,currentAttempt=1,directory,onPostAttempt=()=>{}}) {
  const {createHash}=require('crypto');
  const fs=require('fs');
  const path=require('path');
  const sha=bytes=>createHash('sha256').update(bytes).digest('hex');
  const selected=parseRecoverySelector(typeof selector==='string'?selector:JSON.stringify(selector));
  if(!selected || !Number.isSafeInteger(currentRun) || currentRun<=selected.run_id || !/^[1-9]\d*$/.test(String(prNumber))) throw new Error('Input-repair provenance requires an exact earlier retained run and pull request');
  if(!['evaluate','compare'].includes(assessment?.mode) || assessment.canonical!==true) throw new Error('Input-repair provenance requires a canonical evaluate or compare assessment');
  const slug=`${owner}/${repo}`.toLowerCase();
  const {withRetry}=await createTokenAwareRetry({github,task:'verifier',capabilities:['read-repo'],minRemaining:50});
  const opts={maxRetries:2,initialDelay:250,maxDelay:1000};
  const read=async fn=>(await withRetry(fn,opts)).data;
  const pull=await read(client=>client.rest.pulls.get({owner,repo,pull_number:Number(prNumber),request:{timeout:15000}}));
  if(pull.merged!==true || !/^[0-9a-f]{40}$/.test(pull.head?.sha||'') || !/^[0-9a-f]{40}$/.test(pull.merge_commit_sha||'')) throw new Error('Provenance target is not a merged pull request');
  const comments=async()=>{
    const rows=[],ids=new Set();let complete=false;
    for(let page=1;page<=10;page++) {
      const response=await withRetry(client=>client.rest.issues.listComments({owner,repo,issue_number:Number(prNumber),per_page:100,page,request:{timeout:15000}}),opts);
      if(!Array.isArray(response.data)) throw new Error('Provenance history incomplete');
      for(const row of response.data) {
        if(ids.has(row.id) || typeof row.body!=='string') throw new Error('Provenance history ambiguous');
        ids.add(row.id);rows.push({author:row.user?.login,url:row.html_url,body:row.body,truncated:false});
      }
      if(!response.headers?.link?.includes('rel="next"')) {complete=true;break;}
    }
    if(!complete) throw new Error('Provenance history incomplete');
    return rows;
  };
  const prefix=`https://github.com/${slug}/pull/${Number(prNumber)}#issuecomment-`;
  const trusted=rows=>rows.filter(row=>TRUSTED_AUTHORS.includes(row.author) && String(row.url).toLowerCase().startsWith(prefix));
  const subject={repo:slug,pr:String(Number(prNumber)),head_sha:pull.head.sha,evaluated_sha:pull.merge_commit_sha};
  const sameAttempt=row=>String(row.run_id)===String(selected.run_id) && String(row.run_attempt)===String(selected.run_attempt);
  const before=await comments();
  // Only authenticated Actions rows of this exact attempt can name the original execution.
  const attempt=[];
  for(const comment of trusted(before)) for(const match of comment.body.matchAll(/<!-- (verifier-event-state\/v1|verifier-corpus-decision\/v1) (\{[^\n]+\}) -->/g)) {
    let row;try {row=JSON.parse(match[2]);} catch {continue;}
    if(!sameAttempt(row) || !Object.entries(subject).every(([key,value])=>String(row[key]).toLowerCase()===value)) continue;
    attempt.push({schema:match[1],row});
  }
  const states=attempt.filter(entry=>entry.schema==='verifier-event-state/v1'&&['pending','incomplete'].includes(entry.row.status)&&entry.row.verdict===undefined);
  if(!attempt.length || states.length!==attempt.length || states.some(({row})=>!sameAssessment(row.assessment_identity,assessment)
      || canonical(row.assessment_identity)!==canonical(assessment))) throw new Error('Original attempt is not exactly one nonterminal canonical assessment');
  const incomplete=[...new Map(states.filter(({row})=>row.status==='incomplete').map(({row})=>[digest(row),row])).values()];
  if(incomplete.length!==1) throw new Error('Original attempt lacks exactly one incomplete state');
  const state=incomplete[0];
  const event=validateEvent(state.verification_event);
  if(states.some(({row})=>validateEvent(row.verification_event).event_id!==event.event_id)
      || Object.entries(subject).some(([key,value])=>event[key]!==value)
      || state.failure_cause!=='retained_provider_evaluation' || state.retry_kind!=='recover_existing_evaluation'
      || state.retryable!==false || state.input_repair!==undefined) throw new Error('Original attempt is not a nonretryable retained provider evaluation');
  // Same ordering guard as retained recovery: any newer canonical or malformed target work blocks.
  guardRecoveryHistory({event,assessment,comments:before,sourceRun:selected.run_id,sourceAttempt:selected.run_attempt,
    currentRun,currentAttempt,recoveryKey:'input-repair-provenance'});
  const proof=await acquireRetainedExecution({github,event,assessment,selector:selected,currentRun,directory,pullRequestTargetOrigin:true});
  const archive=fs.readFileSync(path.join(directory,'verification-recovery-source.zip'));
  if(sha(archive)!==proof.archive_sha256 || archive.length!==proof.archive_bytes) throw new Error('Retained archive changed after authentication');
  const files=readRetainedArchive(archive);
  const stem=assessment.mode==='evaluate'?'evaluation':'comparison';
  const [manifestBytes,resultBytes,receiptBytes]=[files.get('verification-event-manifest.json'),files.get(`${stem}.json`),files.get(`${stem}-execution.json`)];
  if(!manifestBytes || !resultBytes || !receiptBytes) throw new Error('Mandatory retained provenance members missing');
  const original=JSON.parse(manifestBytes),receipt=JSON.parse(receiptBytes),payload=JSON.parse(resultBytes);
  if(canonical(validateEvent(original.verification_event))!==canonical(event) || canonical(original.assessment_identity)!==canonical(state.assessment_identity)
      || original.predecessor_event_id!==state.predecessor_event_id
      || digest(original.request)!==event.request_sha256 || digest(original.material)!==event.material_sha256
      || original.material?.schema!=='verification-material/v1') throw new Error('Retained archive is not the original authenticated event');
  const output=receipt.outputs?.[`${stem}.json`];
  if(receipt.schema!==`workflows-verifier-${stem}-execution/v1` || receipt.mode!==assessment.mode || receipt.exit_code!==0
      || String(receipt.repository).toLowerCase()!==slug
      || String(receipt.source_run_id)!==String(selected.run_id) || String(receipt.source_run_attempt)!==String(selected.run_attempt)
      || BAD_RECEIPT_STATUS.includes(receipt.status) || !output || typeof output!=='object'
      || output.sha256!==sha(resultBytes) || output.bytes!==resultBytes.length || (output.truncated??false)!==false) throw new Error('Retained receipt does not join the retained result');
  const rows=assessment.mode==='evaluate'?[payload]:payload?.results;
  // Every slot must have actually run; provider verdicts are copied, never interpreted.
  if(!Array.isArray(rows) || !rows.length || rows.some(row=>!row || typeof row!=='object' || row.used_llm!==true || row.error
      || !['PASS','CONCERNS','FAIL','UNVERIFIABLE_INPUT'].includes(row.verdict))
      || !rows.some(row=>row.verdict==='UNVERIFIABLE_INPUT')) throw new Error('Retained result is not a completed mixed provider outcome');
  const key=row=>`{"model": ${JSON.stringify(row.model)}, "provider": ${JSON.stringify(row.provider)}, "verdict": ${JSON.stringify(row.verdict)}}`;
  const marker=inputRepairMarker({state,material:original.material,repair:{
    result:{path:`${stem}.json`,raw_sha256:sha(resultBytes),bytes:resultBytes.length},
    receipt:{path:`${stem}-execution.json`,raw_sha256:sha(receiptBytes)},
    provider_verdicts:rows.map(row=>({provider:row.provider_used||'',model:row.model||'',verdict:row.verdict})).sort((a,b)=>key(a)<key(b)?-1:key(a)>key(b)?1:0)}});
  // Exact bytes are idempotent; any other marker for this attempt would make the consumer refuse both.
  const existing=rows2=>{
    const found=[];
    for(const comment of trusted(rows2)) {
      if(comment.body.includes('verifier-input-repair/v1') && !comment.body.match(REPAIR_MARKER)) throw new Error('Existing input-repair provenance is malformed');
      for(const match of comment.body.matchAll(REPAIR_MARKER)) {
        let row;try {row=JSON.parse(match[1]);} catch {throw new Error('Existing input-repair provenance is malformed');}
        if(row.verification_event?.event_id===event.event_id && sameAttempt(row)) found.push(row);
      }
    }
    if(found.some(row=>digest(row)!==digest(marker))) throw new Error('Conflicting input-repair provenance already exists');
    return found.length>0;
  };
  existing(before); // Contradictory publication is never made harmless by a later read.
  // Authentication can involve many API reads. Rebind the subject and complete history
  // immediately before either claiming a duplicate or starting the consequential POST.
  const refreshedPull=await read(client=>client.rest.pulls.get({owner,repo,pull_number:Number(prNumber),request:{timeout:15000}}));
  if(refreshedPull.merged!==true || refreshedPull.head?.sha!==subject.head_sha
      || refreshedPull.merge_commit_sha!==subject.evaluated_sha) throw new Error('Provenance target changed during authentication');
  const refreshedComments=await comments();
  guardRecoveryHistory({event,assessment,comments:refreshedComments,sourceRun:selected.run_id,sourceAttempt:selected.run_attempt,
    currentRun,currentAttempt,recoveryKey:'input-repair-provenance'});
  if(existing(refreshedComments)) return {published:true,duplicate:true,marker};
  const lineage={schema:'verifier-input-repair-publication/v1',input_repair_id:marker.input_repair_id,
    source_run_id:String(selected.run_id),source_run_attempt:String(selected.run_attempt),artifact_id:selected.artifact_id,
    archive_sha256:proof.archive_sha256,publisher_run_id:String(currentRun),publisher_run_attempt:String(currentAttempt),
    provider_generation_performed:false,verdict_authority:false,acceptance_authority:false,retry_authority:false};
  const body=`<!-- verifier-input-repair/v1 ${JSON.stringify(marker)} -->\n<!-- verifier-input-repair-publication/v1 ${JSON.stringify(lineage)} -->\n`
    +`Input-repair provenance for run ${selected.run_id} attempt ${selected.run_attempt}. Provenance only: no verdict, acceptance or retry authority.\n`;
  try {
    // Consequential POST is once-only. Retry only reads, never an uncertain write.
    onPostAttempt();
    const response=await github.rest.issues.createComment({owner,repo,issue_number:Number(prNumber),body,request:{timeout:15000}});
    return {published:true,duplicate:false,comment_id:response.data.id,marker};
  } catch(error) {
    if(existing(await comments())) return {published:true,duplicate:true,reconciled_after_uncertain_post:true,marker};
    const uncertain=new Error('Input-repair provenance outcome uncertain; reconcile authenticated comment identity before retry');
    uncertain.code='VERIFIER_INPUT_REPAIR_PUBLICATION_UNCERTAIN';throw uncertain;
  }
}

module.exports = {executionBinding,reconcilePendingExecution,acquireRetainedExecution,guardRecoveryHistory,guardRetainedRecoveryHistory,publishRetainedReport,readRetainedArchive,publishInputRepairProvenance,recoverAuditedNoJudgeAttempt,verifyAuditedNoJudgeArchive};
