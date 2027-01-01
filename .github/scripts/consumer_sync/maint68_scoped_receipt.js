'use strict';

// Read the existing native Maint68 plan artifact; this is not a new receipt
// publisher or an authority supplied by the refresh caller.
const { createHash } = require('node:crypto');
const { classifySourceDelta } = require('./no_impact_source_delta');
const { readRetainedArchive } = require('../verifier_pending_execution');
const WORKFLOW = '.github/workflows/maint-68-sync-consumer-repos.yml';
const ARTIFACT = 'sync-plan-and-prospective-diffs';
const PREVIEW_TITLE = 'Maint 68 verified no-impact preview';
const PREVIEW_UPLOAD = 'Upload no-impact source delta evidence';
const PREVIEW_PROOF = 'Qualify exact default heads, dependencies and required checks';
const PREVIEW_ADMISSION = 'Require exact default-branch no-impact preview';
const PREVIEW_WORKFLOWS = new Set([
  // Write sync result artifact records skipped sync and job failures as sync_failed (#6428).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '88c3028ee3b0756812c5ab7c0f947de228016445fe4540bb4f57ef16205d32f0',
  // Partial sync failures still hand off to Maint 71 when any repository delivered (#6428).
  // Summary outputs and continue-delivery gating only; preview admission, source resolution,
  // read-only jobs, and artifact publication are unchanged.
  '76b231c6fd0d04fe999e63f9fdfa54f161752a8d7f12c481bc34d417f803a2e3',
  // Maint 68 reconciles and reports product edits and upstream issues (#6134).
  '29c05dec3cc795a800688efc087469e72b124bb82a2ecabbfc9a02cf3e738274',
  // The prepare checkout also includes .github/codex, from the same immutable source commit, so the
  // manifest compiler can read the user_review.md prompt (#6223). Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '57b30c4fd6359a39bf7a6dd7e84fe1b07f32319ec91eef0eb8b0d9dc4f612030',
  // The writer-active warning (#6238) merged with Guard-slot diagnostics (#6048) and missing-result reporting; leaves preview admission and publication intact.
  '511040404b21f594dab30c3a845c00b475340fc2befafc53e1dbc20426368faf',
  // The writer-active warning (#6238) merged with Guard-slot diagnostics (#6048); leaves preview admission and publication intact.
  '345573c0f0df74151ea9b7ca1d3b39ce6e24a3eb2706566176e90b5a2800d183',
  '63fc175f63fce871798e07ba8667607e136f2b1a333673257038860bba553b14',
  // Missing result reporting is confined to the summary job, which previews skip.
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '1db5e40d51786e1e8eeab0c2d894de33a1efd7bd17511b72883dfbe29b803f0a',
  // Guard-slot and PR-number failure diagnostics (#6048).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '31128b569a559f5915bcf3a0ae7585e9acebfbc30214423e5df652cca00acdc7',
  // Twice-weekly Mon/Thu cadence schedule and urgent_reason guard (#6076).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '4abcb23882ec80d3f1301947c572a7e0ee40cdd2bab6583f1585e39b8ba39656',
  // Registers stranske/Manager-Diagnostics in REGISTERED_CONSUMER_REPOS (#6119).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '31f5cba18459c795be8664363a6363f5abc408011441c9a3393bbf976d4279b2',
  // Fleet-wide full-scope refresh digest and narrowed non-canary stand-in delivery handoff (#6024).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  'd8d214357c4c433928579bdcc211ca2fcbb7b599a84587ea4a82edf47b0362c0',
  // Register stranske/Manager-Diagnostics as a consumer repository (#6246).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '5e19baeedad95f1ae999fa985f25724a4cfec5201b409a082511d91e9a544e3b',
  // actions/create-github-app-token digest-only refresh (Renovate #5973 / v3.5.0 acaece7).
  // Preview admission, source resolution, and artifact publication are unchanged.
  '9d1717b82f01f09fd5167fc59eecdbf57ac90e2b6991825eaa045d4a2758bbba',
  // The signed Guard handoff still keeps native previews read-only.
  '56b974ad898c5e8109055cbe215177bdc190f6f5f2afcde9d820ece0122dcddf',
  '2c9cfa30a1732f9180a8fbfc90685b5cc2b0c8d2253d35165890abf70e1e6799',
  '5044309ccf14389e33be6f3a30832a1ceea526eab65798cc8663d1266aaf6082',
  // Pin health-check writes to native workflow token (issue #6429).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  'aa8348c30db62030a46506beaff4a2e6a919aaf90d37695ffd38c8fec9b3f16f',
  // Report failed job step, error excerpt, and failed repositories in notify-failure (issue #6515).
  // Failure-notification job only; preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '05588b0f2cefd9512515f3b54f9a87c0df6b9b9c6c802249ede4b0bd286ef623',
  // Write sync result artifact records pre-sync failures as sync_failed, not no_changes (issue #6553).
  // Per-repo Sync result writer only; preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '330f0a24f584112fcf2391d7e7653c5cad17e4352ce167c106ec31c4538171c9',
  // Product-edit reconciliation: replaced conflicts, co-kept require/import deps, upstream routing (#6453)
  // merged with notify-failure diagnostics (#6515) and pre-sync sync_failed result writer (#6553).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  'e6908fbb0603933b252101fa444dc55b94af0ac74cc05d8fd66d8f9be1b4ee84',
  // Product-edit reconciliation (#6453) on the merged Maint 68 workflow tree after syncing main (#6428).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '101dd2196be9d02a6d639af148a47cef0346bfbdaed407974292bcfc3a7b6cc3',
  // Pre-replacement upstream acknowledgement write, co-kept dependency reporting, and actual upstream failure details (#6453 closer repair).
  // Sync/summary jobs only; preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  'e4a82c30c2433e76a98d56d19fa77327d29bfe79b3e9697667b7e0a334d6cdad',
  // Pre-acknowledge replacement during co-keep discovery so refused writes hold deps (#6453 closer repair P2).
  // Sync/summary jobs only; preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  'f199999a6e6c1edeaefcb344b2cf600ef0863b1dca62ea4f3c12b08bd1929ec3',
  // Persist failed upstream issue-body upserts across summary runs (#6846).
  // Summary job cache restore/save only; preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '7dae841bd86590f210270431c62d9b12676cf3df6904abebb8b7e8893cef9048',
  // Scope pending-queue cache per run attempt and exclude the queue from sync run report (#6581, #6846).
  // Summary job cache restore/save and report reader only; preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '1233a34c2c06694bf2693a811eb05ce3f7c81016a2e25af55631a339',
  // Skip pending-upsert cache restore/save on preview and force dry-run for summary reconciliation (#6846).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '5d51dadefbad7b2112a970e71660f4420ecd3a5173a89d72277dd3158aa64edf',
  // Prepare job grants issues:read and GH_TOKEN so source-delta plans union upstream program holds (#6764).
  // Preview admission, source resolution, read-only jobs, and artifact publication are unchanged.
  '483b778288228378f5b4953e54053707427cd790343c921dc5ff6ab53e186487',
]);
const PREPARE = 'Prepare sync from manifest';
const UPLOAD = 'Upload plan and prospective-diff evidence';
const AUTHORIZE = 'Authorize canary payload mutation';
const SELECT = 'Build phase-gated repo matrix';
const CONTINUE = 'Start generated delivery reconciliation';
const CANARIES = 'config/consumer_sync_canaries.json';
const MAX_BYTES = 4 * 1024 * 1024;
// Controllers inject withRetry from createTokenAwareRetry using their existing
// authenticated client. Bound outer retries as well as each native request.
const READ_RETRY = Object.freeze({ maxRetries: 2, initialDelay: 250, maxDelay: 1000 });
const sha = value => createHash('sha256').update(value).digest('hex');
const commit = value => typeof value === 'string' && /^[a-f0-9]{40}$/.test(value);
const hash = value => typeof value === 'string' && /^sha256:[a-f0-9]{64}$/.test(value);
const positive = value => Number.isSafeInteger(value) && value > 0;
const need = (value, reason) => { if (!value) throw new Error(reason); };

function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') return `{${Object.keys(value).sort()
    .map(key => `${JSON.stringify(key)}:${canonical(value[key])}`).join(',')}}`;
  return JSON.stringify(value);
}
const ascii = text => text.replace(/[\u007f-\uffff]/g, char => `\\u${char.charCodeAt(0).toString(16).padStart(4, '0')}`);
function sorted(value) {
  if (Array.isArray(value)) return value.map(sorted);
  if (value && typeof value === 'object') return Object.fromEntries(Object.keys(value).sort().map(key => [key, sorted(value[key])]));
  return value;
}
function producerJson(bytes) {
  const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  const value = JSON.parse(text);
  // All four fixed members are emitted by the existing sorted Python JSON
  // producer. Exact reserialization also rejects duplicate JSON members.
  need(text === ascii(JSON.stringify(sorted(value), null, 2)) + '\n', 'noncanonical_native_plan_json');
  return value;
}
function validatePlan(plan) {
  need(plan && Object.keys(plan).sort().join(',') === 'entries,manifest_sha256,plan_id,removals,schema,version'
    && plan.schema === 'workflows.consumer-sync-plan/v1' && plan.version === 1
    && hash(plan.plan_id) && hash(plan.manifest_sha256) && Array.isArray(plan.entries)
    && Array.isArray(plan.removals), 'invalid_native_plan');
  const { plan_id: id, ...core } = plan;
  need(id === `sha256:${sha(Buffer.from('consumer-sync-plan\0' + ascii(canonical(core))))}`, 'native_plan_digest_mismatch');
  const targets = [...plan.entries, ...plan.removals].map(row => row?.target);
  need(targets.every(target => typeof target === 'string' && target && !target.startsWith('/')
    && !target.includes('\\') && target.split('/').every(part => part && part !== '.' && part !== '..'))
    && new Set(targets).size === targets.length, 'invalid_native_plan_targets');
  return targets.sort();
}
function repositories(rows) {
  need(Array.isArray(rows) && rows.every(row => typeof row === 'string' && /^[\w.-]+\/[\w.-]+$/.test(row))
    && new Set(rows).size === rows.length, 'invalid_native_phase_repositories');
  return [...rows].sort();
}
function singleReceiverEntry(plan, full, scope) {
  if (scope.mode !== 'source-delta' || plan.entries.length !== 1 || plan.removals.length) return null;
  const [entry] = plan.entries;
  if (entry.delivery !== 'copy' || entry.is_directory !== false || entry.prune
    || entry.sync_mode !== null || entry.include_repos?.length !== 1
    || !Array.isArray(entry.skip_repos) || entry.skip_repos.length
    || !Array.isArray(entry.requires) || entry.requires.length
    || !full.entries.some(row => canonical(row) === canonical(entry))) return null;
  return entry;
}

function proveEmptyCanaryProjection({ workflow, config, phase, plan, entry, configured }) {
  const registryBlock = workflow.match(/^  REGISTERED_CONSUMER_REPOS: \|\n((?:    [^\n]+\n)+)/m);
  need(registryBlock, 'native_no_impact_registry_unreadable');
  const registry = repositories(registryBlock[1].trim().split('\n').map(repo => repo.trim()));
  const canaries = repositories(config?.canaries?.map(row => row.repo));
  const [receiver] = repositories(entry.include_repos);
  need(canonical(canaries) === canonical(configured) && canaries.every(repo => registry.includes(repo))
    && registry.includes(receiver) && !canaries.includes(receiver),
  'native_no_impact_registry_mismatch');
  need(phase.version === 1 && phase.promotion_allowed === false
    && canonical(repositories(phase.canaries?.map(row => row.repo))) === canonical(canaries)
    && canonical(repositories(phase.matrix?.repo)) === canonical(canaries),
  'native_no_impact_matrix_mismatch');
  const rows = phase.prospective_diffs;
  need(Array.isArray(rows) && canonical(repositories(rows.map(row => row.repo))) === canonical(registry)
    && rows.every(row => row.desired_hash === plan.plan_id && row.canary === canaries.includes(row.repo)
      && canonical(row.affected_paths) === canonical(row.repo === receiver ? [entry.target] : [])),
  'native_no_impact_projection_mismatch');

  // This is evidence of an empty historical canary projection and a run that
  // did not start. It is neither required-check evidence nor writer authority.
  return { receiver, target: entry.target, canaries, registered_consumers: registry,
    registered_consumer_count: registry.length };
}

// Whole reviewed producer versions, including source consumption after the
// initial validation. An inserted checkout/effect step must not preserve this
// positive exclusion proof merely by leaving the initial checks unchanged.
const SOURCE_WORKFLOWS = new Set([
  // Write sync result artifact records skipped sync and job failures as sync_failed (#6428).
  // Immutable source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '88c3028ee3b0756812c5ab7c0f947de228016445fe4540bb4f57ef16205d32f0',
  // Partial sync failures still hand off to Maint 71 when any repository delivered (#6428).
  // Summary run-report outputs, failure naming, and continue-delivery gating only; immutable source
  // resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '76b231c6fd0d04fe999e63f9fdfa54f161752a8d7f12c481bc34d417f803a2e3',
  // Maint 68 reconciles and reports product edits and upstream issues (#6134).
  '29c05dec3cc795a800688efc087469e72b124bb82a2ecabbfc9a02cf3e738274',
  // The prepare checkout also includes .github/codex, from the same immutable source commit, so the
  // manifest compiler can read the user_review.md prompt (#6223). Source resolution, validation, scoped authorization, and plan publication are unchanged.
  '57b30c4fd6359a39bf7a6dd7e84fe1b07f32319ec91eef0eb8b0d9dc4f612030',
  // The writer-active warning (#6238) merged with Guard-slot diagnostics (#6048) and missing-result reporting; leaves scoped source binding and authorization intact.
  '511040404b21f594dab30c3a845c00b475340fc2befafc53e1dbc20426368faf',
  // The writer-active warning (#6238) merged with Guard-slot diagnostics (#6048); leaves scoped source binding and authorization intact.
  '345573c0f0df74151ea9b7ca1d3b39ce6e24a3eb2706566176e90b5a2800d183',
  '63fc175f63fce871798e07ba8667607e136f2b1a333673257038860bba553b14',
  // The Guard shipment adds a promotion check; the frozen-source canary inputs are preserved.
  '56b974ad898c5e8109055cbe215177bdc190f6f5f2afcde9d820ece0122dcddf',
  '2c9cfa30a1732f9180a8fbfc90685b5cc2b0c8d2253d35165890abf70e1e6799',
  // The read-only no-impact preview does not change the ordinary producer's source binding.
  '5044309ccf14389e33be6f3a30832a1ceea526eab65798cc8663d1266aaf6082',
  // Frozen-source validation precedes force; source checkout and consumption remain bound.
  '077b454913ab2f6877bc161916b49314467a3a2cce08adeb795ee9e125bee03a',
  '038ff08fed8ca2ff28e036ba4ebe03b6d1291232e66ae7d39b90432cb4df0f77',
  // Reviewed historical producers preserve the same resolved source checkout.
  'd52252dab8a2322021b39a68651592c4e212cdbb98e807750e5db75c00b99235',
  'e24c6413cf57f7e1c3ff536cc581164044afb74aa11fd048caf5b96f099313e9',
  '5684f184111d02e8c9ee270d47c9f59c593da686b9155360ae6eba3f18348579',
  'dc9bf6ee45d4d8527bce8e75d721d8922189bd3f85eac23a9b5f9d7c7226ec98',
  'c8ed3fdd00ca577b9f8d5d9c58670ed6c2e389d81cc2a515876678ec76864f91',
  // No-op deliveries keep the existing head's own source identity in the PR body; the source
  // checkout and its consumption are unchanged from the previous version (Workflows#4466 follow-up).
  'd6dfc503a0c90c7b40fdfc7e7ead7b0f3776a31a495c7967f723332665d91928',
  // Adds the failure-alert resolve-alert and report-refusal jobs, which write only issue
  // comments/state and never consume the source or touch a consumer; prepare only records a selector refusal as an output.
  'e6f00c2e6835ebcf449a48bed2e84f24f04179914fa9199fd92168d1fbd00990',
  // Missing staging inventory stops publication. Source resolution, checkout, and upload are unchanged.
  '8ff84ede3c45b5d063c72058e9ce396031ae3fc862225d53980e6d1113000330',
  // Verify tracked leaves and stage the selected paths. Source identity and artifacts are unchanged.
  '686ee6836c50bf8d3603749e76dfb5ae1a69e4232c5a323379b5646ff61400cb',
  // Directory pruning uses the same immutable checkout, plan artifact and exact staging inventory.
  'b926353a6aeeab767b3d73a18e76924f41a1f5e7eabf69831a832236af6f4cb9',
  // Named promotions add a title marker and carry unchanged rows in the continuation job.
  // Canary source resolution, checkout, validation and plan publication are unchanged.
  '83bb655d8a247196b56601fe5daaa451e058850693364f3c6a9c32865e7ef468',
  // The sync-label step only checks that labels-core.yml labels exist (no create/recolour).
  // Source resolution, checkout, validation and plan publication are unchanged.
  '927b1c666fcfc0290cda1b4edd146fedf5cc5f35d3c944334ec0984a2fb1872d',
  // Comment-only: the daily-ordering comment names when Health 68 actually runs
  // (cohesion round-2 A2/D7). No step, input or job changed.
  '566dba1a08f40c6f535dc30fffc9dfa9ecb2e3155589da7f198e788ee29c6a10',
  // Filters removal staging and application using the compiled recipient exclusions.
  // Immutable source resolution, authorization, and artifact publication are unchanged.
  '8d7396430f731bdb673604909cef75649f57b086d34ff8cd3e5ea2696af5f497',
  // Path-only: the summary jobs load sync_run_contract.js from .github/scripts/consumer_sync/
  // (cohesion round-3 M5). Source resolution, checkout, validation and plan publication are unchanged.
  '2b90037edb61268596c3ee9f04ab88bd8a3493c02cdd26399ec442050884622c',
  // Path-only: the refresh guard and promotion-health step load maint71_merge_sync_prs.js from
  // .github/scripts/consumer_sync/ (cohesion cleanup). Source resolution, checkout, validation
  // and plan publication are unchanged.
  '4d98626a21683bb001bdc8a8ad7f291c9da1e68a17ca6a8b3094b96b76e9c9ee',
  // Zizmor excessive-permissions 2026-11-29 (#5556): workflow-level issues:write moved to job-level
  // on notify-failure and resolve-alert. Those jobs comment/close alert issues only; source
  // resolution, checkout, validation and plan publication are unchanged.
  'ee1e680d3d71f43f6eb1c16788e755e0ba41ca66219d9f866416b0e0cdd9496c',
  // Action SHA pin refresh 2026-11-30 (#5613 / #5611): actions/create-github-app-token updated to
  // v3.4.0 (f418cff) and actions/download-artifact updated to v8 (9000827). Source resolution,
  // checkout, validation, authorization, and plan publication are unchanged.
  '0621027a837d44cae27958832f75539e589b1f96910a4c1c5281d28a87a10f2b',
  // Receipt-only preview excludes writer jobs and leaves the delivery path unchanged.
  '418429b588728af4d7f1ffab8edeeaf62b8b43b40cde2e46c604c6f37e97ddde',
  // A pinned one-receiver no-effect canary still produces native inventory and skips every consumer.
  '9622c71290b80370968893954439172fab696122e332b89af3befe9e43f78de7',
  // The retired LMS pilot still emits a complete read-only source receipt.
  '499e64b3c845457745949b7f1d3f77048b4518cb84f9443030032019a10d6ab0',
  // actions/create-github-app-token digest-only refresh (Renovate #5973 / v3.5.0 acaece7).
  // Source resolution, checkout, validation, authorization, and plan publication are unchanged.
  '9d1717b82f01f09fd5167fc59eecdbf57ac90e2b6991825eaa045d4a2758bbba',
  // Fleet-wide full-scope refresh digest and narrowed non-canary stand-in delivery handoff (#6024).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  'd8d214357c4c433928579bdcc211ca2fcbb7b599a84587ea4a82edf47b0362c0',
  // Twice-weekly Mon/Thu cadence schedule and urgent_reason guard (#6076).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '4abcb23882ec80d3f1301947c572a7e0ee40cdd2bab6583f1585e39b8ba39656',
  // Registers stranske/Manager-Diagnostics in REGISTERED_CONSUMER_REPOS (#6119).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '31f5cba18459c795be8664363a6363f5abc408011441c9a3393bbf976d4279b2',
  // Register stranske/Manager-Diagnostics as a consumer repository (#6246).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '5e19baeedad95f1ae999fa985f25724a4cfec5201b409a082511d91e9a544e3b',
  // Guard-slot and PR-number failure diagnostics (#6048).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '31128b569a559f5915bcf3a0ae7585e9acebfbc30214423e5df652cca00acdc7',
  // The summary job reports missing result names and fails after publishing its report.
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '1db5e40d51786e1e8eeab0c2d894de33a1efd7bd17511b72883dfbe29b803f0a',
  // Pin health-check writes to native workflow token (issue #6429).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  'aa8348c30db62030a46506beaff4a2e6a919aaf90d37695ffd38c8fec9b3f16f',
  // Report failed job step, error excerpt, and failed repositories in notify-failure (issue #6515).
  // Failure-notification job only; source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '05588b0f2cefd9512515f3b54f9a87c0df6b9b9c6c802249ede4b0bd286ef623',
  // Write sync result artifact records pre-sync failures as sync_failed, not no_changes (issue #6553).
  // Per-repo Sync result writer only; source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '330f0a24f584112fcf2391d7e7653c5cad17e4352ce167c106ec31c4538171c9',
  // Product-edit reconciliation: replaced conflicts, co-kept require/import deps, upstream routing (#6453)
  // merged with notify-failure diagnostics (#6515) and pre-sync sync_failed result writer (#6553).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  'e6908fbb0603933b252101fa444dc55b94af0ac74cc05d8fd66d8f9be1b4ee84',
  // Product-edit reconciliation (#6453) on the merged Maint 68 workflow tree after syncing main (#6428).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '101dd2196be9d02a6d639af148a47cef0346bfbdaed407974292bcfc3a7b6cc3',
  // Pre-replacement upstream acknowledgement write, co-kept dependency reporting, and actual upstream failure details (#6453 closer repair).
  // Sync/summary jobs only; source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  'e4a82c30c2433e76a98d56d19fa77327d29bfe79b3e9697667b7e0a334d6cdad',
  // Pre-acknowledge replacement during co-keep discovery so refused writes hold deps (#6453 closer repair P2).
  // Sync/summary jobs only; source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  'f199999a6e6c1edeaefcb344b2cf600ef0863b1dca62ea4f3c12b08bd1929ec3',
  // Persist failed upstream issue-body upserts across summary runs (#6846).
  // Summary job cache restore/save only; source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '7dae841bd86590f210270431c62d9b12676cf3df6904abebb8b7e8893cef9048',
  // Scope pending-queue cache per run attempt and exclude the queue from sync run report (#6581, #6846).
  // Summary job cache restore/save and report reader only; source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '1233a34c2c06694bf2693a811eb05ce3f7c81016a2e25af55631a339',
  // Skip pending-upsert cache restore/save on preview and force dry-run for summary reconciliation (#6846).
  // Summary job cache restore/save and reconciliation inputs only; source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '5d51dadefbad7b2112a970e71660f4420ecd3a5173a89d72277dd3158aa64edf',
  // Prepare job grants issues:read and GH_TOKEN so source-delta plans union upstream program holds (#6764).
  // Source resolution, checkout, validation, scoped authorization, and plan publication are unchanged.
  '483b778288228378f5b4953e54053707427cd790343c921dc5ff6ab53e186487',
]);

async function readScopedCanaryReceiptUncached({ withRetry, context, run, defaultBranch = 'main', candidates, noImpactPreview = false }) {
  const proof = {};
  let source, sourceMode;
  const location = { owner: context.repo.owner, repo: context.repo.repo };
  const repository = `${location.owner}/${location.repo}`.toLowerCase();
  const read = async (method, args) => {
    proof.last_read = `actions.${method}`;
    return (await withRetry(client => client.rest.actions[method]({
      ...location, ...args, request: { timeout: 15000, retries: 0 },
    }), READ_RETRY)).data;
  };
  const pages = async (method, args, key) => {
    const result = [], seen = new Set(); let total;
    for (let page = 1; page <= 10; page++) {
      const data = await read(method, { ...args, per_page: 100, page });
      need(Array.isArray(data?.[key]) && Number.isSafeInteger(data.total_count) && data.total_count >= 0,
        'native_scope_inventory_unreadable');
      need(total === undefined || total === data.total_count, 'native_scope_inventory_changed'); total = data.total_count;
      for (const row of data[key]) { need(positive(row.id) && !seen.has(row.id), 'native_scope_inventory_duplicate'); seen.add(row.id); result.push(row); }
      if (result.length === total) return result;
      need(data[key].length && result.length < total, 'native_scope_inventory_incomplete');
    }
    throw new Error('native_scope_inventory_bound');
  };
  try {
    need(positive(run?.id) && positive(run.run_attempt) && commit(run.head_sha), 'native_scope_run_identity_absent');
    const actual = await read('getWorkflowRunAttempt', { run_id: run.id, attempt_number: run.run_attempt });
    need(actual.id === run.id && actual.run_attempt === run.run_attempt && actual.head_sha === run.head_sha
      && actual.path === WORKFLOW && ['workflow_dispatch', 'schedule'].includes(actual.event) && actual.head_branch === defaultBranch
      && actual.repository?.full_name?.toLowerCase() === repository && positive(actual.repository?.id)
      && actual.head_repository?.id === actual.repository.id, 'native_scope_run_mismatch');
    proof.run_id = actual.id; proof.run_attempt = actual.run_attempt; proof.head_sha = actual.head_sha;
    // GitHub timestamps its run record and its attempt record independently.
    const initialRun = noImpactPreview ? await read('getWorkflowRun', { run_id: actual.id }) : null;
    const jobs = await pages('listJobsForWorkflowRunAttempt', { run_id: actual.id, attempt_number: actual.run_attempt }, 'jobs');
    const prepares = jobs.filter(job => job.name === PREPARE);
    need(prepares.length === 1 && prepares[0].run_id === actual.id && prepares[0].head_sha === actual.head_sha,
      'native_scope_prepare_mismatch');
    const prepare = prepares[0];
    const step = name => { const found = (prepare.steps || []).filter(row => row.name === name); need(found.length === 1, 'native_scope_step_ambiguous'); return found[0]; };
    const readSourceFile = async (filePath, ref = actual.head_sha) => {
      proof.last_read = filePath === WORKFLOW ? 'repos.getContent.workflow'
        : filePath === CANARIES ? 'repos.getContent.canaries' : 'repos.getContent.report';
      const response = await withRetry(client => client.rest.repos.getContent({ ...location, path: filePath,
        ref, request: { timeout: 15000, retries: 0 } }), READ_RETRY);
      const file = response.data;
      need(file?.encoding === 'base64' && typeof file.content === 'string', 'native_scope_workflow_source_unreadable');
      const bytes = Buffer.from(file.content, 'base64');
      need(file.sha === createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex'), 'native_scope_workflow_blob_mismatch');
      return { bytes, blob: file.sha };
    };
    const workflow = await readSourceFile(WORKFLOW), workflowDigest = sha(workflow.bytes);
    const knownWorkflow = SOURCE_WORKFLOWS.has(workflowDigest);
    const title = String(actual.display_title || '').trim().replace(/\s+/g, ' ');
    if (noImpactPreview) {
      need(repository === 'stranske/workflows' && actual.event === 'workflow_dispatch' && title === PREVIEW_TITLE && actual.run_attempt === 1
        && actual.status === 'completed' && actual.conclusion === 'success'
        && prepare.status === 'completed' && prepare.conclusion === 'success'
        && PREVIEW_WORKFLOWS.has(workflowDigest), 'native_no_impact_preview_origin');
      const expected = ['Validate sync files', 'Generate summary', CONTINUE,
        'Create failure issue', 'Report refused dispatch input', 'Close resolved failure alert',
        'Read native no-impact canary receipt'];
      // The GitHub matrix placeholder is the only expected Sync job on a
      // read-only dispatch. Refuse unknown, executed, or ambiguous jobs.
      const skipped = jobs.filter(job => job.name !== PREPARE);
      const names = [...expected, 'Sync ${{ matrix.repo }}'];
      need(skipped.length === names.length && names.every(name => skipped.filter(job => job.name === name).length === 1)
        && skipped.every(job => job.run_id === actual.id && job.head_sha === actual.head_sha
          && job.status === 'completed' && job.conclusion === 'skipped')
        && [PREVIEW_ADMISSION, PREVIEW_PROOF, SELECT, 'Resolve immutable plan scope',
          'Validate immutable source reachability'].every(name => step(name).conclusion === 'success')
        && step(AUTHORIZE).conclusion === 'skipped', 'native_no_impact_preview_jobs');
    }
    if (actual.event === 'schedule') {
      need(knownWorkflow, 'native_scope_schedule_workflow_unverified');
      const guard = workflowDigest === '5684f184111d02e8c9ee270d47c9f59c593da686b9155360ae6eba3f18348579' ? '' : ' guard=delivery-v1';
      need(title === `Maint 68 canary auto source=${actual.head_sha} candidates=* dry=false${guard}`,
        'native_scope_schedule_identity_mismatch');
    }
    // This exact reviewed DAG cannot admit any consumer job without prepare
    // outputs. Positive native bootstrap evidence is required; missing fields
    // and general cancellation are not no-start proof. Summary's only executed
    // module is independently fixed to its reviewed pure report implementation.
    const names = ['Prepare sync from manifest', 'Validate sync files', 'Sync ${{ matrix.repo }}',
      'Start generated delivery reconciliation', 'Create failure issue', 'Generate summary'];
    const bootstrap = workflowDigest === 'd52252dab8a2322021b39a68651592c4e212cdbb98e807750e5db75c00b99235'
      // This exact native tree also closes the cancelled local setup composite
      // and its transitive fs-only helper; a same-workflow future tree is not proof.
      && actual.head_sha === '67829b6145644352661b56f5251344cf952d0a64'
      && actual.run_attempt === 1 && actual.status === 'completed' && actual.conclusion === 'cancelled'
      && prepare.status === 'completed' && prepare.conclusion === 'cancelled'
      && prepare.runner_id === 0 && prepare.runner_name === '' && Array.isArray(prepare.steps) && prepare.steps.length === 0
      && jobs.length === names.length && names.every(name => jobs.filter(job => job.name === name).length === 1)
      && jobs.every(job => job.run_id === actual.id && job.head_sha === actual.head_sha && job.status === 'completed')
      && jobs.filter(job => !['Prepare sync from manifest','Generate summary'].includes(job.name)).every(job =>
        job.conclusion === 'cancelled' && Array.isArray(job.steps) && job.steps.length === 0
        && Object.hasOwn(job,'runner_id') && [null,0].includes(job.runner_id))
      && (() => { const summary=jobs.find(job => job.name === 'Generate summary');
        const expected = [
          ['Set up job','success'], ['Checkout','success'], ['Download sync result artifacts','success'],
          ['Build sync run report','success'], ['Generate summary','success'],
          ['Setup promotion health API client','cancelled'],
          ['Report sealed plans awaiting promotion','skipped'], ['Upload sync run report','skipped'],
          ['Post Checkout','skipped'], ['Complete job',null],
        ];
        return summary.conclusion === 'cancelled' && Array.isArray(summary.steps)
          && summary.steps.length === expected.length && expected.every(([name,conclusion],index) =>
            summary.steps[index]?.name === name && summary.steps[index]?.conclusion === conclusion);
      })();
    if (bootstrap) {
      // Historical path at the fixed bootstrap head above; the module moved to consumer_sync/ later.
      const reportModule = await readSourceFile('.github/scripts/sync_run_contract.js');
      need(sha(reportModule.bytes) === '10d28ca1485d2e3cf8630b915d3964c7f7103983511e2088a1135bc5e79ead46', 'native_scope_bootstrap_report_source_unverified');
      const emptyArtifacts = await pages('listWorkflowRunArtifacts', { run_id: actual.id }, 'artifacts');
      need(emptyArtifacts.length === 0, 'native_scope_bootstrap_artifacts_present');
      const fresh = await read('getWorkflowRun', { run_id: actual.id });
      need(fresh.id === actual.id && fresh.run_attempt === 1 && fresh.head_sha === actual.head_sha
        && fresh.status === 'completed' && fresh.conclusion === 'cancelled', 'native_scope_attempt_changed');
      return { state: 'not_started', reason: 'native_scope_bootstrap_not_started', proof: { ...proof,
        workflow_blob_sha: workflow.blob, report_module_sha256: sha(reportModule.bytes), bootstrap_not_started: true } };
    }
    const sourceSteps = ['Resolve immutable plan scope', 'Checkout', 'Validate immutable source reachability'];
    const match = title.match(/^Maint 68 canary (full|auto|source-delta)\s+source=([a-f0-9]{40}) candidates=(\S+) dry=false(?: drift=[a-f0-9]{64})?(?: guard=delivery-v1)?$/);
    if (sourceSteps.every(name => step(name).conclusion === 'success') && knownWorkflow && match) {
      source = match[2];
      sourceMode = match[1] === 'source-delta' ? 'source-delta' : 'full';
      proof.source_identity_bound = true;
      proof.workflow_blob_sha = workflow.blob;
    }
    const artifacts = await pages('listWorkflowRunArtifacts', { run_id: actual.id }, 'artifacts');
    const selected = artifacts.filter(artifact => artifact.name === ARTIFACT);
    need(selected.length === 1, 'native_scope_artifact_absent_or_ambiguous');
    const artifact = await read('getArtifact', { artifact_id: selected[0].id });
    need(artifact.id === selected[0].id && artifact.name === ARTIFACT && artifact.expired === false
      && artifact.size_in_bytes > 0 && artifact.size_in_bytes <= MAX_BYTES && hash(artifact.digest)
      && artifact.workflow_run?.id === actual.id && artifact.workflow_run.head_sha === actual.head_sha
      && artifact.workflow_run.head_branch === defaultBranch && artifact.workflow_run.repository_id === actual.repository.id
      && artifact.workflow_run.head_repository_id === actual.repository.id, 'native_scope_artifact_identity_mismatch');
    const upload = step(noImpactPreview ? PREVIEW_UPLOAD : UPLOAD), at = Date.parse(artifact.created_at);
    need(upload.conclusion === 'success' && Number.isFinite(at) && at >= Date.parse(upload.started_at)
      && at <= Date.parse(upload.completed_at) + 1000, 'native_scope_artifact_attempt_window');
    const archive = Buffer.from(await read('downloadArtifact', { artifact_id: artifact.id, archive_format: 'zip' }));
    need(archive.length > 0 && archive.length <= MAX_BYTES && `sha256:${sha(archive)}` === artifact.digest,
      'native_scope_archive_digest');
    const archiveMembers = ['manifest.json', 'manifest.full.json', 'sync-plan-scope.json', 'sync-phase-selection.json'];
    if (noImpactPreview) archiveMembers.push('sync-no-impact-projection.json');
    const files = readRetainedArchive(archive, { maxEntries: archiveMembers.length, maxBytes: MAX_BYTES });
    need(files.size === archiveMembers.length && archiveMembers.every(name => files.has(name)), 'native_scope_archive_members');
    const plan = producerJson(files.get('manifest.json')), full = producerJson(files.get('manifest.full.json'));
    const scope = producerJson(files.get('sync-plan-scope.json')), phase = producerJson(files.get('sync-phase-selection.json'));
    const targets = validatePlan(plan); validatePlan(full);
    need(scope.schema === 'workflows.consumer-sync-plan-scope/v1' && ['full', 'source-delta'].includes(scope.mode)
      && scope.plan_id === plan.plan_id && scope.full_plan_id === full.plan_id && plan.manifest_sha256 === full.manifest_sha256
      && commit(scope.source_commit) && (!source || source === scope.source_commit)
      && (!sourceMode || sourceMode === scope.mode)
      && (scope.mode === 'source-delta' ? commit(scope.base_sha) : scope.base_sha === '')
      && scope.selected_entry_count === plan.entries.length && scope.selected_removal_count === plan.removals.length
      && canonical(scope.selected_targets) === canonical(targets), 'native_scope_plan_binding');
    const configured = repositories(candidates), selectedRepos = repositories(phase.selected_repos);
    if (noImpactPreview) {
      const registryBlock = workflow.bytes.toString('utf8').match(/^  REGISTERED_CONSUMER_REPOS: \|\n((?:    [^\n]+\n)+)/m);
      need(registryBlock, 'native_no_impact_preview_registry');
      const registry = repositories(registryBlock[1].trim().split(/\s+/));
      const { primary, dependencies, receiver } = classifySourceDelta({ plan, full, scope, registry });
      need(!configured.includes(receiver) && configured.every(repo => registry.includes(repo))
        && phase.phase === 'preview' && phase.version === 1 && phase.plan_id === plan.plan_id
        && phase.promotion_allowed === false && selectedRepos.length === 0
        && repositories(phase.matrix?.repo).length === 0
        && canonical(repositories(phase.canaries?.map(row => row.repo))) === canonical(configured)
        && canonical(repositories(phase.prospective_diffs?.map(row => row.repo))) === canonical(registry),
      'native_no_impact_preview_matrix');
      const projection = producerJson(files.get('sync-no-impact-projection.json'));
      need(projection.receiver === receiver && projection.target === primary.target
        && projection.target_source === primary.resolved_source && projection.content_sha256 === primary.content_sha256
        && projection.ownership_policy_sha256 === sha(JSON.stringify(sorted({
          owners: projection.owners, policies: projection.policies,
        }), null, 2))
        && canonical(repositories(projection.owners?.map(row => row.repository))) === canonical(configured)
        && canonical(repositories(projection.policies?.map(row => row.repository))) === canonical(configured)
        && projection.policies.every(row => row.head === projection.rows?.find(entry => entry.repo === row.repository)?.head
          && Array.isArray(row.policy?.gateRuns) && row.policy.gateRuns.length > 0
          && row.policy.gateRuns.every(positive))
        && canonical(repositories(projection.rows?.map(row => row.repo))) === canonical(registry)
        && projection.rows.every(row => commit(row.head) && canonical(row.changed_paths)
          === canonical(row.repo === receiver ? [primary.target] : [])),
      'native_no_impact_preview_projection');
      need(phase.prospective_diffs.every(row => row.desired_hash === plan.plan_id
        && row.canary === configured.includes(row.repo) && canonical(row.affected_paths)
          === canonical([...dependencies.map(entry => entry.target),
            ...(row.repo === receiver ? [primary.target] : [])].sort())),
      'native_no_impact_preview_compiler_projection');
      const finalAttempt = await read('getWorkflowRunAttempt', {
        run_id: actual.id, attempt_number: actual.run_attempt,
      });
      const refreshed = await read('getWorkflowRun', { run_id: actual.id });
      const terminal = value => value?.id === actual.id && value.run_attempt === actual.run_attempt
        && value.head_sha === actual.head_sha && value.status === 'completed' && value.conclusion === 'success'
        && Number.isFinite(Date.parse(value.updated_at));
      need([initialRun, refreshed, actual, finalAttempt].every(terminal)
        && refreshed.updated_at === initialRun.updated_at && finalAttempt.updated_at === actual.updated_at,
      'native_no_impact_preview_attempt_changed');
      return { state: 'preview_verified', plan_id: plan.plan_id, plan_scope: scope.mode,
        scope_base_sha: scope.base_sha, source_commit: scope.source_commit, plan, full, scope,
        proof: { ...proof, artifact_id: artifact.id, archive_sha256: sha(archive),
          prepare_job_id: prepare.id, workflow_blob_sha: workflow.blob, projection } };
    }

    let expected = configured;
    if (actual.event === 'workflow_dispatch' && proof.source_identity_bound && match[3] !== '*') {
      expected = repositories(match[3].split(','));
      need(expected.every(repo => configured.includes(repo)), 'native_scope_phase_binding');
      if (expected.length < configured.length) {
        // The reviewed dispatch name exposes inputs.repos. A narrowed receipt
        // also requires the selector's native step and complete phase matrix.
        need(phase.version === 1 && step(SELECT).conclusion === 'success'
          && canonical(repositories(phase.canaries?.map(row => row.repo))) === canonical(configured)
          && canonical(repositories(phase.matrix?.repo)) === canonical(expected), 'native_scope_phase_binding');
      }
    }
    need(phase.schema === 'workflows.consumer-sync-phase-selection/v1' && phase.phase === 'canary'
      && phase.plan_id === plan.plan_id && canonical(expected) === canonical(selectedRepos), 'native_scope_phase_binding');
    const refreshed = await read('getWorkflowRun', { run_id: actual.id });
    need(refreshed.id === actual.id && refreshed.run_attempt === actual.run_attempt && refreshed.head_sha === actual.head_sha
      && refreshed.status === actual.status && refreshed.conclusion === actual.conclusion, 'native_scope_attempt_changed');
    Object.assign(proof, { artifact_id: artifact.id, archive_sha256: sha(archive), prepare_job_id: prepare.id });
    const auth = step(AUTHORIZE), consumers = jobs.filter(job => /^Sync /.test(job.name));
    let state = 'unknown';
    if (actual.status === 'completed' && actual.conclusion === 'success') {
      // A skipped latest rerun cannot erase an earlier attempt's possible
      // effects. Only the original native attempt can establish no start.
      if (actual.run_attempt === 1 && auth.conclusion === 'skipped' && consumers.length && consumers.every(job => job.run_id === actual.id
        && job.head_sha === actual.head_sha && job.status === 'completed' && job.conclusion === 'skipped')) state = 'not_started';
      if (auth.conclusion === 'success' && consumers.length === expected.length
        && expected.every(repo => consumers.filter(job => job.name === `Sync ${repo}` && job.run_id === actual.id
          && job.head_sha === actual.head_sha && job.status === 'completed' && job.conclusion === 'success').length === 1)) state = 'completed';
    }
    const entry = singleReceiverEntry(plan, full, scope);
    if (entry && state === 'not_started' && proof.source_identity_bound === true && match[3] === '*') {
      try {
        const continuation = jobs.filter(job => job.name === CONTINUE);
        need(continuation.length === 1 && continuation[0].run_id === actual.id
          && continuation[0].head_sha === actual.head_sha && continuation[0].status === 'completed'
          && continuation[0].conclusion === 'skipped' && step(SELECT).conclusion === 'success',
        'native_no_impact_jobs_unverified');
        const config = await readSourceFile(CANARIES, scope.source_commit);
        const projection = proveEmptyCanaryProjection({
          workflow: workflow.bytes.toString('utf8'), config: JSON.parse(config.bytes),
          phase, plan, entry, configured,
        });
        const final = await read('getWorkflowRun', { run_id: actual.id });
        need(final.id === actual.id && final.run_attempt === actual.run_attempt
          && final.head_sha === actual.head_sha && final.status === actual.status
          && final.conclusion === actual.conclusion && final.updated_at === actual.updated_at,
        'native_no_impact_attempt_changed');
        proof.no_impact_canary_projection = { ...projection, canary_config_blob_sha: config.blob };
      } catch (_) { /* Never turn missing no-impact evidence into promotion authority. */ }
    }
    return { state, ...(state === 'unknown' ? { reason: 'native_scope_effect_disposition_unknown' } : {}),
      plan_id: plan.plan_id, plan_scope: scope.mode, scope_base_sha: scope.base_sha,
      source_commit: scope.source_commit, plan, candidates: expected, proof };
  } catch (error) {
    if (Number.isSafeInteger(error?.status) && error.status >= 100 && error.status <= 599) proof.http_status = error.status;
    return { state: 'unknown', ...(source ? { source_commit: source } : {}), reason: String(error.message || error), proof };
  }
}

// Only positive, terminal native receipts are reusable. Every caller still
// obtains current run metadata from Actions, so a rerun invalidates its old key.
// This directory is restored/saved only by the trusted default-branch workflow.
async function readScopedCanaryReceipt(args) {
  const fs = require('node:fs'), path = require('node:path');
  const directory = args.cacheDir || process.env.MAINT68_RECEIPT_CACHE;
  const run = args.run;
  let key, file;
  if (directory && run?.status === 'completed' && positive(run.id)
    && positive(run.run_attempt) && commit(run.head_sha)
    && Number.isFinite(Date.parse(run.updated_at))) {
    const identity = { repository: `${args.context.repo.owner}/${args.context.repo.repo}`,
      run: Object.fromEntries(['id', 'run_attempt', 'head_sha', 'updated_at', 'status',
        'conclusion', 'path', 'event', 'head_branch', 'display_title'].map(k => [k, run[k]])),
      repository_id: run.repository?.id, repository_name: run.repository?.full_name,
      head_repository_id: run.head_repository?.id,
      default_branch: args.defaultBranch || 'main', candidates: [...args.candidates].sort(),
      reader: sha(Buffer.concat([fs.readFileSync(__filename),
        fs.readFileSync(require.resolve('../verifier_pending_execution'))])) };
    key = sha(canonical(identity));
    file = path.join(directory, `${key}.json`);
    try {
      const bytes = fs.readFileSync(file);
      need(bytes.length <= MAX_BYTES * 2, 'native_scope_cache_bound');
      const entry = JSON.parse(bytes);
      need(entry.key === key && entry.sha256 === sha(canonical(entry.receipt)), 'native_scope_cache_digest');
      const receipt = entry.receipt;
      need(['completed', 'not_started'].includes(receipt.state)
        && receipt.proof?.run_id === run.id && receipt.proof.run_attempt === run.run_attempt
        && receipt.proof.head_sha === run.head_sha, 'native_scope_cache_binding');
      if (receipt.plan) validatePlan(receipt.plan);
      return receipt;
    } catch (_) {
      // A missing/corrupt cache is a cache miss, never a native disposition.
    }
  }
  const receipt = await readScopedCanaryReceiptUncached(args);
  if (file && ['completed', 'not_started'].includes(receipt.state)) {
    const entry = { key, sha256: sha(canonical(receipt)), receipt };
    try {
      fs.mkdirSync(directory, { recursive: true });
      const temporary = `${file}.${process.pid}.tmp`;
      fs.writeFileSync(temporary, JSON.stringify(entry));
      fs.renameSync(temporary, file);
    } catch (_) {
      // Cache storage must not turn a verified result into an API retry.
    }
  }
  return receipt;
}

module.exports = { readScopedCanaryReceipt, readNoImpactPreview: args =>
  readScopedCanaryReceiptUncached({ ...args, noImpactPreview: true }) };
