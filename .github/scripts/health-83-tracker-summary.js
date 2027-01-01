'use strict';

const SUMMARY_START_MARKER = '<!-- health-83-tracker-summary:start -->';
const SUMMARY_END_MARKER = '<!-- health-83-tracker-summary:end -->';

function formatWindow(period = {}) {
  const start = typeof period?.start === 'string' ? period.start.trim() : '';
  const end = typeof period?.end === 'string' ? period.end.trim() : '';
  if (start && end) {
    return `\`${start}\` → \`${end}\``;
  }
  if (start || end) {
    return `\`${start || end}\``;
  }
  return 'unknown';
}

function formatGeneratedPrs(metrics = {}, thresholds = {}) {
  const rawCount = metrics?.generated_prs;
  const count = Number(rawCount);
  if (rawCount === null || rawCount === undefined || rawCount === '' || !Number.isFinite(count)) {
    return 'unknown';
  }
  const rawTarget = thresholds?.generated_prs;
  const target = Number(rawTarget);
  if (
    rawTarget !== null &&
    rawTarget !== undefined &&
    rawTarget !== '' &&
    Number.isFinite(target)
  ) {
    return `${count} (target ≤ ${target})`;
  }
  return `${count}`;
}

function formatTopLane(metrics = {}) {
  const counts =
    metrics?.created && typeof metrics.created === 'object'
      ? metrics.created
      : metrics?.lane_counts && typeof metrics.lane_counts === 'object'
        ? metrics.lane_counts
        : {};
  const entries = Object.entries(counts)
    .filter(
      ([lane, value]) =>
        lane !== 'owner-excluded' &&
        value !== null &&
        value !== undefined &&
        value !== '' &&
        Number.isFinite(Number(value)),
    )
    .map(([lane, value]) => [lane, Number(value)]);

  let maxCount = 0;
  for (const [, count] of entries) {
    if (count > maxCount) {
      maxCount = count;
    }
  }
  if (maxCount <= 0) {
    return 'none (0 PRs)';
  }
  const leaders = entries
    .filter(([, count]) => count === maxCount)
    .map(([lane]) => `\`${lane}\``);
  const unit = maxCount === 1 ? 'PR' : 'PRs';
  return `${leaders.join(', ')} (${maxCount} ${unit})`;
}

function formatReportLink(reportUrl) {
  const url = typeof reportUrl === 'string' ? reportUrl.trim() : '';
  if (!url) {
    return 'unavailable';
  }
  return `[View newest report](${url})`;
}

function buildTrackerSummaryBlock(report = {}, options = {}) {
  const state = String(report?.advisory_slo?.state || 'unknown').trim() || 'unknown';
  const metrics = report?.metrics && typeof report.metrics === 'object' ? report.metrics : {};
  const thresholds =
    report?.thresholds && typeof report.thresholds === 'object' ? report.thresholds : {};
  const reportUrl = options?.reportUrl ?? report?.report_url ?? '';

  return [
    SUMMARY_START_MARKER,
    '## Current status',
    '',
    `- **State:** \`${state}\``,
    `- **Window:** ${formatWindow(metrics.period)}`,
    `- **Generated PRs:** ${formatGeneratedPrs(metrics, thresholds)}`,
    `- **Top lane:** ${formatTopLane(metrics)}`,
    `- **Newest report:** ${formatReportLink(reportUrl)}`,
    SUMMARY_END_MARKER,
  ].join('\n');
}

function updateTrackerIssueBody(existingBody, report = {}, options = {}) {
  const body = String(existingBody ?? '');
  const block = buildTrackerSummaryBlock(report, options);
  const startIndex = body.indexOf(SUMMARY_START_MARKER);
  const endIndex =
    startIndex === -1
      ? -1
      : body.indexOf(SUMMARY_END_MARKER, startIndex + SUMMARY_START_MARKER.length);

  if (startIndex !== -1 && endIndex !== -1) {
    const before = body.slice(0, startIndex);
    const after = body.slice(endIndex + SUMMARY_END_MARKER.length);
    return `${before}${block}${after}`;
  }

  if (!body.trim()) {
    return block;
  }

  return `${block}\n\n${body}`;
}

module.exports = {
  SUMMARY_END_MARKER,
  SUMMARY_START_MARKER,
  buildTrackerSummaryBlock,
  formatTopLane,
  updateTrackerIssueBody,
};
