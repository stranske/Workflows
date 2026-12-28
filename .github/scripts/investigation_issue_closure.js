'use strict';

const fs = require('fs');
const path = require('path');
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');

const execFileAsync = promisify(execFile);

/** Directory of committed markers consumed by the keepalive finish job. */
const CLOSE_NOT_PLANNED_DIR = '.github/keepalive/close-not-planned';
const COMMENT_MARKER_PREFIX = '<!-- investigation-close-not-planned:';

function closureCommentMarker(issueNumber) {
  return `${COMMENT_MARKER_PREFIX}${issueNumber} -->`;
}

function buildInvestigationNotPlannedComment({ issueNumber, advisoryRef, evidence, trackingPr }) {
  const lines = [
    closureCommentMarker(issueNumber),
    'Closing as **not planned**: the advisory finding does not reproduce on current `main`; behavior matches the linked-issue acceptance contract.',
    '',
  ];
  if (advisoryRef) {
    lines.push(`- Related advisory / merged context: ${advisoryRef}`);
  }
  if (trackingPr) {
    lines.push(`- Investigation PR: #${trackingPr}`);
  }
  lines.push(
    '- `acceptanceGatePlan` in `.github/scripts/keepalive_loop.js` loads acceptance from the linked issue; prose-only criteria yield `total: 0` and `complete: true` for deterministic gates without runnable commands.',
    '- `evaluateKeepaliveLoop` still schedules `verify-acceptance` before verification completes, and does not stop with `action: stop` solely because deterministic gates report zero commands.',
    '- Regression evidence: Node test `linked prose-only issue ignores PR make test gate and still requires verification` in `.github/scripts/__tests__/keepalive-loop.test.js`.',
  );
  if (evidence?.extra?.length) {
    for (const line of evidence.extra) {
      lines.push(`- ${line}`);
    }
  }
  return lines.join('\n');
}

function listLocalMarkers(repoRoot) {
  const dir = path.join(repoRoot, CLOSE_NOT_PLANNED_DIR);
  if (!fs.existsSync(dir)) return [];
  return fs
    .readdirSync(dir)
    .filter(name => name.endsWith('.json'))
    .map(name => path.join(dir, name));
}

function parseMarkerPayload(raw, label) {
  let data;
  try {
    data = JSON.parse(raw);
  } catch (error) {
    throw new Error(`${label}: invalid JSON (${error.message})`);
  }
  const issueNumber = Number(data.issue_number);
  if (!Number.isInteger(issueNumber) || issueNumber <= 0) {
    throw new Error(`${label}: issue_number must be a positive integer`);
  }
  return {
    issue_number: issueNumber,
    advisory_ref: data.advisory_ref != null ? String(data.advisory_ref) : '',
    tracking_pr: data.tracking_pr != null ? Number(data.tracking_pr) : null,
    evidence: data.evidence && typeof data.evidence === 'object' ? data.evidence : {},
    test_name_pattern:
      data.test_name_pattern != null
        ? String(data.test_name_pattern)
        : 'linked prose-only issue ignores PR make test gate',
  };
}

async function readMarkerFromRef({ github, context, ref, markerPath }) {
  try {
    const { data } = await github.rest.repos.getContent({
      ...context.repo,
      path: markerPath,
      ref,
    });
    if (Array.isArray(data) || data.type !== 'file' || !data.content) {
      return null;
    }
    const raw = Buffer.from(data.content, data.encoding === 'base64' ? 'base64' : 'utf8').toString('utf8');
    return parseMarkerPayload(raw, markerPath);
  } catch (error) {
    if (error.status === 404) return null;
    throw error;
  }
}

async function runRegressionTest({ repoRoot, testNamePattern }) {
  const testFile = path.join(repoRoot, '.github/scripts/__tests__/keepalive-loop.test.js');
  await execFileAsync(
    process.execPath,
    [
      '--test',
      '--test-isolation=none',
      `--test-name-pattern=${testNamePattern}`,
      testFile,
    ],
    {
      cwd: repoRoot,
      env: { ...process.env, NODE_TEST_CONTEXT: 'child' },
      maxBuffer: 10 * 1024 * 1024,
    },
  );
}

async function hasClosureComment({ github, context, issueNumber }) {
  const marker = closureCommentMarker(issueNumber);
  const comments = await github.paginate(github.rest.issues.listComments, {
    ...context.repo,
    issue_number: issueNumber,
    per_page: 100,
  });
  return comments.some(comment => (comment.body || '').includes(marker));
}

async function closeInvestigationIssueAsNotPlanned({
  github,
  context,
  core,
  marker,
  repoRoot,
  trackingPr,
}) {
  const log = (message) => (core?.info || console.log)(message);
  const { data: issue } = await github.rest.issues.get({
    ...context.repo,
    issue_number: marker.issue_number,
  });
  if (issue.pull_request) {
    log(`#${marker.issue_number}: skip (tracked item is a pull request)`);
    return { closed: false, reason: 'is-pr' };
  }
  if (issue.state === 'closed') {
    log(`#${marker.issue_number}: already closed (${issue.state_reason || 'unknown reason'})`);
    return { closed: false, reason: 'already-closed' };
  }

  await runRegressionTest({ repoRoot, testNamePattern: marker.test_name_pattern });

  if (await hasClosureComment({ github, context, issueNumber: marker.issue_number })) {
    log(`#${marker.issue_number}: closure comment already present`);
  } else {
    const body = buildInvestigationNotPlannedComment({
      issueNumber: marker.issue_number,
      advisoryRef: marker.advisory_ref,
      evidence: marker.evidence,
      trackingPr: trackingPr || marker.tracking_pr,
    });
    await github.rest.issues.createComment({
      ...context.repo,
      issue_number: marker.issue_number,
      body,
    });
    log(`#${marker.issue_number}: posted not-planned closure comment`);
  }

  await github.rest.issues.update({
    ...context.repo,
    issue_number: marker.issue_number,
    state: 'closed',
    state_reason: 'not_planned',
  });
  log(`#${marker.issue_number}: closed as not_planned`);
  return { closed: true, reason: 'closed' };
}

async function applyPendingInvestigationClosures({
  github,
  context,
  core,
  repoRoot,
  pullNumber,
}) {
  if (!pullNumber) {
    (core?.info || console.log)('No pull number; skipping investigation closures');
    return { processed: [] };
  }
  const { data: pull } = await github.rest.pulls.get({
    ...context.repo,
    pull_number: pullNumber,
  });
  const ref = pull.head.sha;
  const processed = [];
  const localMarkers = listLocalMarkers(repoRoot);
  const markerNames = new Set(localMarkers.map(p => path.basename(p)));
  // Also discover markers that exist only on the PR head (not yet on the default checkout ref).
  try {
    const { data: tree } = await github.rest.repos.getContent({
      ...context.repo,
      path: CLOSE_NOT_PLANNED_DIR,
      ref,
    });
    if (Array.isArray(tree)) {
      for (const entry of tree) {
        if (entry.type === 'file' && entry.name.endsWith('.json')) {
          markerNames.add(entry.name);
        }
      }
    }
  } catch (error) {
    if (error.status !== 404) throw error;
  }

  for (const name of markerNames) {
    const markerPath = `${CLOSE_NOT_PLANNED_DIR}/${name}`;
    const marker =
      (await readMarkerFromRef({ github, context, ref, markerPath }))
      || (fs.existsSync(path.join(repoRoot, markerPath))
        ? parseMarkerPayload(fs.readFileSync(path.join(repoRoot, markerPath), 'utf8'), markerPath)
        : null);
    if (!marker) continue;
    const result = await closeInvestigationIssueAsNotPlanned({
      github,
      context,
      core,
      marker,
      repoRoot,
      trackingPr: pullNumber,
    });
    processed.push({ issue_number: marker.issue_number, ...result });
  }
  return { processed };
}

async function createGithubFromWorkflowsApp({ appId, privateKey }) {
  if (!appId || !privateKey) {
    throw new Error('WORKFLOWS_APP_ID and WORKFLOWS_APP_PRIVATE_KEY are required');
  }
  const { createAppAuth } = require('@octokit/auth-app');
  const { Octokit } = require('@octokit/rest');
  const auth = createAppAuth({ appId, privateKey });
  const appOctokit = new Octokit({
    authStrategy: createAppAuth,
    auth: { appId, privateKey },
  });
  const { data: installations } = await appOctokit.apps.listInstallations();
  if (installations.length === 0) {
    throw new Error('No installations found for WORKFLOWS app');
  }
  const { token } = await auth({
    type: 'installation',
    installationId: installations[0].id,
  });
  return new Octokit({ auth: token });
}

function parseOwnerRepo(repository) {
  const [owner, repo] = String(repository || '').split('/');
  if (!owner || !repo) {
    throw new Error('Repository must be owner/name');
  }
  return { owner, repo };
}

async function main() {
  const pullNumber = Number(process.argv[2]);
  if (!Number.isInteger(pullNumber) || pullNumber <= 0) {
    console.error('Usage: node investigation_issue_closure.js <pull_number>');
    process.exit(2);
  }
  const repository = process.env.GITHUB_REPOSITORY || 'stranske/Workflows';
  const repoRoot = process.env.GITHUB_WORKSPACE || path.resolve(__dirname, '../..');
  const github = await createGithubFromWorkflowsApp({
    appId: process.env.WORKFLOWS_APP_ID,
    privateKey: process.env.WORKFLOWS_APP_PRIVATE_KEY,
  });
  const context = { repo: parseOwnerRepo(repository) };
  const { processed } = await applyPendingInvestigationClosures({
    github,
    context,
    repoRoot,
    pullNumber,
  });
  console.log(JSON.stringify({ processed }, null, 2));
}

if (require.main === module) {
  main().catch(error => {
    console.error(error);
    process.exit(1);
  });
}

module.exports = {
  CLOSE_NOT_PLANNED_DIR,
  buildInvestigationNotPlannedComment,
  applyPendingInvestigationClosures,
  closeInvestigationIssueAsNotPlanned,
  runRegressionTest,
  createGithubFromWorkflowsApp,
  parseOwnerRepo,
};