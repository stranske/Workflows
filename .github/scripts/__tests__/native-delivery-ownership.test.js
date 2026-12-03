'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync, writeFileSync, mkdtempSync, mkdirSync, rmSync, symlinkSync } = require('node:fs');
const { execFileSync, spawnSync } = require('node:child_process');
const { resolve, join } = require('node:path');
const { tmpdir } = require('node:os');
const ownership = require('../consumer_sync/native_delivery_ownership');

const MARKER = ownership.MARKER;
const head = 'e94b4eb786e9d7dff8cb9e24e2dbfcf77e36278d';
const repository = ownership.LMS;
const branch = 'sync/workflows-delivery';
const ordinaryMessage = `Changes synced from sync-manifest.yml
Consumer-sync plan ID: sha256:856033459e0c2b6136d7438721e8a489707de3fe35fd2ef6ea528e76403cb104
Plan scope: source-delta
Scope base SHA: c4302cebccec3fd6c2f56715e16f55f93037a739
Source commit: 3562ab63febeb2134e57b6191ed3892050449186`;
const nativeMessage = ordinaryMessage + `
Native no-impact producer run: 47215690261
Native no-impact producer attempt: 1
Native no-impact source receipt run: 47215690260
Native no-impact archive SHA256: ${'a'.repeat(64)}
Native no-impact ownership policy SHA256: ${'b'.repeat(64)}`;

const workflowPath = '.github/workflows/maint-68-sync-consumer-repos.yml';
const scriptPath = '.github/scripts/consumer_sync/maint71_merge_sync_prs.js';
const root = resolve(__dirname, '../../..');
function source(file) {
  return process.env.OWNERSHIP_BEFORE
    ? execFileSync('git', ['show', `${process.env.OWNERSHIP_BEFORE}:${file}`], { cwd: root, encoding: 'utf8' })
    : readFileSync(join(root, file), 'utf8');
}
const workflow = source(workflowPath);
const maint71 = source(scriptPath);
const extract = (text, start, end) => {
  const first = text.indexOf(start), last = text.indexOf(end, first);
  assert.ok(first >= 0 && last > first, start);
  return text.slice(first, last);
};

function maint68Boundary({ body, message, seenHead = head, readFails = false, orphan = false, merged = [] }) {
  const temp = mkdtempSync(join(tmpdir(), 'native-owner-'));
  try {
    mkdirSync(join(temp, 'consumer'));
    mkdirSync(join(temp, '.native-tools/.github/scripts'), { recursive: true });
    symlinkSync(resolve(__dirname, '../consumer_sync'), join(temp, '.native-tools/.github/scripts/consumer_sync'));
    mkdirSync(join(temp, 'workflows/.github/scripts'), { recursive: true });
    writeFileSync(join(temp, 'workflows/.github/scripts/create_signed_sync_commit.js'), 'console.log(process.env.TEST_VERIFICATION);\n');
    const verify = JSON.stringify({ sha: head, verified: true, verification_reason: 'valid' });
    const helper = workflow.includes('          read_lms_delivery_ownership()')
      ? extract(workflow, '          read_lms_delivery_ownership()', '          hold_ready_pr()') : '';
    const guard = orphan
      ? extract(workflow, '          # Remote branch exists but no PR was found', '          # Create the current-generation branch')
      : extract(workflow, '            existing_body_file=$(mktemp)', '            # shellcheck disable=SC2016');
    const script = `
      existing_head="$HEAD_FOR_TEST" existing_verification="$TEST_VERIFICATION"
      existing_pr="$PR_FOR_TEST" branch_name=sync/workflows-delivery
      existing_body_file="$PWD/existing-body"
      function gh() {
        [ "$FAIL_FOR_TEST" = 0 ] || return 2
        if [[ "$*" == *'--state merged'* ]]; then printf '%s' "$MERGED_JSON"
        elif [ "$2" = list ]; then echo '[]'; elif [[ "$*" == *headRefOid* ]]; then
          printf '%s' "$PR_JSON"; else printf '%s' "$PR_BODY"; fi
      }
      function git() {
        case "$1" in
          show) [ "$FAIL_FOR_TEST" = 0 ] || return 2; printf '%s' "$COMMIT_FOR_TEST" ;;
          ls-remote) printf '%s\\trefs/heads/sync/workflows-delivery\\n' "$HEAD_FOR_TEST" ;;
          rev-parse) printf '%s' "$HEAD_FOR_TEST" ;;
          fetch|merge-base) : ;;
          push) printf '%s\\n' remote-write ;;
        esac
      }
      ${helper}
      ${guard}
      printf '%s\\n' admitted
    `;
    return spawnSync('bash', ['-e', '-c', script], { cwd: join(temp, 'consumer'), encoding: 'utf8',
      env: { ...process.env, TARGET_REPOSITORY: repository, HEAD_FOR_TEST: head, PR_FOR_TEST: orphan ? '' : '895',
        TEST_VERIFICATION: verify, PR_JSON: JSON.stringify({ body, headRefOid: seenHead }), PR_BODY: body,
        COMMIT_FOR_TEST: message, MERGED_JSON: JSON.stringify(merged), FAIL_FOR_TEST: readFails ? '1' : '0', NO_IMPACT_EXPECTED_BASE: '' },
    });
  } finally { rmSync(temp, { recursive: true, force: true }); }
}

async function maint71Boundary({ body, message, seenHead = head, readFails = false, native = false }) {
  const start = maint71.indexOf('let heldNativeLms = false;');
  const end = maint71.indexOf('      if (cleanupBranches', start);
  const code = maint71.slice(start, end);
  const execute = new (Object.getPrototypeOf(async function () {}).constructor)(
    'syncPRs', 'repository', 'NATIVE_LMS_RECEIVER', 'NATIVE_LMS_MARKER', 'nativeLmsCampaign', 'results',
    'withRetry', 'classifyNativeDelivery', 'syncBranchForHash', 'generatedPrsForSyncSelector',
    'selectedSyncHash', 'syncMetadata', 'parseDeliveryRecord', 'admitsNativeLmsDelivery', 'owner', 'repo',
    `for (const once of [0]) { ${code}\n return syncPRs.length; } return 0;`,
  );
  const mock = { head: { ref: branch, sha: head }, number: 895, body };
  const calls = [];
  const admit = await execute([mock], repository, repository, MARKER, native, [],
    callback => callback({ rest: { repos: { getCommit: async ({ ref }) => {
      calls.push(ref);
      if (readFails) throw new Error('commit lookup failed');
      return { data: { sha: seenHead, commit: { message, verification: { verified: true, reason: 'valid' } } } };
    } } } }), ownership.classifyNativeDelivery, () => branch, prs => prs, 'delivery',
    () => null, () => null, () => true, 'stranske', 'learning-management-system');
  return { admit, calls };
}

test('ordinary Maint68 holds stripped, conflicting and unreadable native ownership but preserves ordinary refresh', () => {
  for (const input of [
    { body: '', message: nativeMessage },
    { body: MARKER, message: ordinaryMessage },
    { body: MARKER, message: nativeMessage },
    { body: 'ordinary', message: ordinaryMessage, seenHead: '0'.repeat(40) },
    { body: '', message: nativeMessage, readFails: true },
  ]) {
    const result = maint68Boundary(input);
    assert.notEqual(result.status, 0, result.stdout + result.stderr);
    assert.doesNotMatch(result.stdout, /admitted|remote-write/);
  }
  assert.match(maint68Boundary({ body: 'ordinary', message: ordinaryMessage }).stdout, /admitted/);
});

test('ordinary Maint68 preserves a signed orphan stable ref with no PR or marker', () => {
  const result = maint68Boundary({ body: '', message: nativeMessage, orphan: true });
  assert.notEqual(result.status, 0, result.stdout + result.stderr);
  assert.doesNotMatch(result.stdout, /admitted|remote-write/);
  assert.match(maint68Boundary({ body: '', message: ordinaryMessage, orphan: true }).stdout, /remote-write/);
  const consumed = { headRefOid: head, body: MARKER, isCrossRepository: false, baseRefName: 'main',
    mergeCommit: { oid: 'a'.repeat(40) } };
  assert.match(maint68Boundary({ body: '', message: nativeMessage, orphan: true, merged: [consumed] }).stdout, /remote-write/);
  const wrongHead = maint68Boundary({ body: '', message: nativeMessage, orphan: true,
    merged: [{ ...consumed, headRefOid: 'b'.repeat(40) }] });
  assert.notEqual(wrongHead.status, 0);
  assert.doesNotMatch(wrongHead.stdout, /remote-write/);
});

test('ordinary Maint71 holds missing markers and conflicts at the actual stable-ref admission boundary', async () => {
  for (const input of [
    { body: '', message: nativeMessage },
    { body: MARKER, message: ordinaryMessage },
    { body: 'ordinary', message: ordinaryMessage, seenHead: '0'.repeat(40) },
  ]) {
    assert.deepEqual(await maint71Boundary(input), { admit: 0, calls: [head] });
  }
  assert.deepEqual(await maint71Boundary({ body: 'ordinary', message: ordinaryMessage }), { admit: 1, calls: [head] });
  await assert.rejects(maint71Boundary({ body: '', message: nativeMessage, readFails: true }), /commit lookup failed/);
});

test('native Maint71 requires agreement and never ignores conflicting head ownership', async () => {
  assert.equal((await maint71Boundary({ body: MARKER, message: nativeMessage, native: true })).admit, 1);
  assert.equal((await maint71Boundary({ body: MARKER, message: ordinaryMessage, native: true })).admit, 0);
  assert.equal((await maint71Boundary({ body: '', message: nativeMessage, native: true })).admit, 0);
});

test('ordinary Maint68 summary loads Maint71 from the actual sparse footprint without LMS config', () => {
  const { cpSync } = require('node:fs');
  const temp = mkdtempSync(join(tmpdir(), 'native-owner-sparse-'));
  try {
    const summary = extract(workflow, '    name: Generate summary', '      - name: Download sync result artifacts');
    assert.match(summary, /\.github\/scripts\n\s+\.github\/actions\/setup-api-client\n\s+config\/consumer_sync_canaries.json/);
    cpSync(join(root, '.github/scripts'), join(temp, '.github/scripts'), {
      recursive: true, filter: path => !path.includes('/__tests__'),
    });
    mkdirSync(join(temp, 'config'));
    cpSync(join(root, 'config/consumer_sync_canaries.json'), join(temp, 'config/consumer_sync_canaries.json'));
    assert.doesNotThrow(() => execFileSync(process.execPath, ['-e',
      "require('./.github/scripts/consumer_sync/maint71_merge_sync_prs').reportSealedPromotionHealth"], { cwd: temp }));
  } finally { rmSync(temp, { recursive: true, force: true }); }
});
