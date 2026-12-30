const ISSUE_MARKER_SCHEMA = 'consumer-sync-canary-stuck-issue/v1';
const ISSUE_MARKER_PREFIX = '<!-- consumer-sync-canary-stuck:v1 ';
const ISSUE_MARKER_RE = /<!-- consumer-sync-canary-stuck:v1 \{[\s\S]*?\} -->/;

function canaryStuckWatch(report) {
  const remediation = report && report.sync_remediation ? report.sync_remediation : {};
  const present = Object.prototype.hasOwnProperty.call(remediation, 'canary_delivery_watch');
  const watch = remediation.canary_delivery_watch || {};
  const globalErrors = Array.isArray(remediation.global_errors) ? remediation.global_errors : [];
  const lookupErrors = Array.isArray(watch.lookup_errors) ? watch.lookup_errors : [];
  const incomplete =
    watch.complete === false ||
    lookupErrors.length > 0 ||
    globalErrors.length > 0;
  const complete = present && !incomplete;
  return {
    present,
    complete,
    max_age_hours: watch.max_age_hours || 24,
    pull_requests: Array.isArray(watch.pull_requests) ? watch.pull_requests : [],
    past_limit_count: Number(watch.past_limit_count || 0),
    past_limit_with_open_thread_count: Number(watch.past_limit_with_open_thread_count || 0),
  };
}

function formatHoldDetail(item) {
  const merge = item.mergeStateStatus ? String(item.mergeStateStatus) : 'unknown';
  const rawThreads = item.open_review_thread_count;
  let threadText;
  if (rawThreads == null || !Number.isFinite(Number(rawThreads))) {
    threadText = 'unknown open review thread count';
  } else {
    const threads = Number(rawThreads);
    threadText = threads === 1 ? '1 open review thread' : `${threads} open review threads`;
  }
  return `merge state \`${merge}\`, ${threadText}`;
}

function formatCanaryStuckIssueBody(watch, options = {}) {
  const now = options.now || new Date().toISOString();
  const runUrl = options.runUrl || '';
  const past = (watch.pull_requests || []).filter((item) => item.past_limit);
  const lines = [
    '## Canary sync delivery standing still',
    '',
    'A configured canary still has an open current-plan sync pull request past the',
    `${watch.max_age_hours}h delivery lease. Other repositories wait for the canaries.`,
    '',
    '### Pull requests past the limit',
  ];
  if (past.length === 0) {
    lines.push('- None');
  } else {
    for (const item of past) {
      lines.push(
        `- \`${item.repo}#${item.number}\` (${item.age_hours}h open): ${formatHoldDetail(item)}`,
      );
    }
  }
  lines.push('');
  if (runUrl) {
    lines.push(`Health 68 run: ${runUrl}`);
    lines.push('');
  }
  const marker = {
    schema: ISSUE_MARKER_SCHEMA,
    updated_at: now,
    past_limit_count: watch.past_limit_count,
    deliveries: past.map((item) => ({
      repo: item.repo,
      number: item.number,
      age_hours: item.age_hours,
    })),
  };
  lines.push(`${ISSUE_MARKER_PREFIX}${JSON.stringify(marker)} -->`);
  return lines.join('\n');
}

async function reconcileCanaryStuckIssue({
  github,
  context,
  core,
  report,
  withRetry,
  runUrl,
}) {
  const { findOrCreateTracker, updateTrackerBody } = require('../sync_tracker_state.js');
  const watch = canaryStuckWatch(report);
  const title = '🚧 Canary sync delivery standing still';
  const label = 'consumer-sync';
  const now = new Date().toISOString();
  const trackerArgs = {
    github,
    context,
    label,
    titlePattern: /^🚧 Canary sync delivery standing still$/,
    markerPattern: /consumer-sync-canary-stuck:v1/,
    durable: false,
    includeAutomatedLabel: false,
    core,
    withRetry,
  };

  if (watch.past_limit_count <= 0) {
    if (!watch.present || !watch.complete) {
      core.info(
        'Skipping canary stuck-delivery close: drift report or canary delivery watch is incomplete.',
      );
      return { closed: false, skippedIncomplete: true };
    }
    const tracker = await findOrCreateTracker({
      ...trackerArgs,
      createIfMissing: false,
    });
    if (!tracker) {
      core.info('No open canary stuck-delivery issue to close.');
      return { closed: false };
    }
    await withRetry(
      (client) =>
        client.rest.issues.update({
          ...context.repo,
          issue_number: tracker.number,
          state: 'closed',
          state_reason: 'completed',
        }),
      { github },
    );
    core.notice(`Closed canary stuck-delivery alert #${tracker.number}`);
    return { closed: true, number: tracker.number };
  }

  const body = formatCanaryStuckIssueBody(watch, { now, runUrl });
  const tracker = await findOrCreateTracker({
    ...trackerArgs,
    title,
    body,
    labels: ['priority:high', 'consumer-sync'],
  });
  if (!tracker) {
    return { opened: false };
  }
  if (!tracker.sync_tracker_created) {
    await updateTrackerBody({
      github,
      context,
      tracker,
      newBody: body,
      preserveDurableHeader: false,
      core,
      withRetry,
    });
  }
  core.notice(
    `${tracker.sync_tracker_created ? 'Opened' : 'Updated'} canary stuck-delivery alert #${tracker.number}`,
  );
  return { opened: true, number: tracker.number, created: tracker.sync_tracker_created };
}

module.exports = {
  ISSUE_MARKER_RE,
  canaryStuckWatch,
  formatCanaryStuckIssueBody,
  reconcileCanaryStuckIssue,
};