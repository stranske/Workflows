'use strict';

const { ensureRateLimitWrapped } = require('./github-rate-limited-wrapper.js');

const USER_REVIEW_MARKER = '<!-- user-review:v1 -->';
const MAX_POINTS = 5;
// agents-user-review.yml posts with github.token. Anyone who can comment can type the markers,
// so they count only on this account's comments and reviews.
const REVIEW_PUBLISHER = 'github-actions[bot]';

function headMarker(headSha) {
  return `<!-- user-review-head:${headSha} -->`;
}

function modelMarker(reviewModel) {
  const model = typeof reviewModel === 'string' ? reviewModel.trim() : '';
  if (!model) {
    return '';
  }
  return `<!-- user-review-model:${model} -->`;
}

function isPublishedUserReview(entry) {
  const login = (entry && entry.user && entry.user.login) || '';
  const body = (entry && entry.body) || '';
  return login === REVIEW_PUBLISHER && body.includes(USER_REVIEW_MARKER);
}

function normalizePath(rawPath) {
  if (typeof rawPath !== 'string') {
    return '';
  }
  let normalized = rawPath.trim().replace(/\\/g, '/');
  if (normalized.startsWith('./')) {
    normalized = normalized.slice(2);
  }
  if (normalized.startsWith('b/')) {
    normalized = normalized.slice(2);
  }
  if (
    !normalized ||
    normalized.startsWith('/') ||
    normalized.split('/').includes('..')
  ) {
    return '';
  }
  return normalized;
}

function parseReviewPayload(rawInput) {
  let parsed = rawInput;
  if (typeof rawInput === 'string') {
    const trimmed = rawInput.trim();
    if (!trimmed) {
      return { ok: false, reason: 'review output is empty' };
    }
    const fenceMatch = trimmed.match(/^```(?:json)?\s*([\s\S]*?)\s*```$/i);
    const jsonText = fenceMatch ? fenceMatch[1].trim() : trimmed;
    try {
      parsed = JSON.parse(jsonText);
    } catch (error) {
      return { ok: false, reason: `invalid JSON: ${error.message}` };
    }
  }

  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { ok: false, reason: 'review JSON root must be an object' };
  }
  if (!Array.isArray(parsed.points)) {
    return { ok: false, reason: 'review JSON must include a "points" array' };
  }
  if (parsed.points.length > MAX_POINTS) {
    return {
      ok: false,
      reason: `review JSON contains ${parsed.points.length} points (maximum is ${MAX_POINTS})`,
    };
  }

  const points = [];
  for (let idx = 0; idx < parsed.points.length; idx += 1) {
    const item = parsed.points[idx];
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      return { ok: false, reason: `points[${idx}] must be an object` };
    }
    const path = normalizePath(item.path);
    if (!path) {
      return { ok: false, reason: `points[${idx}].path must be a non-empty relative path` };
    }
    if (!Number.isInteger(item.line) || item.line < 1) {
      return { ok: false, reason: `points[${idx}].line must be a positive integer` };
    }
    for (const field of ['input', 'outcome', 'rule']) {
      if (typeof item[field] !== 'string' || !item[field].trim()) {
        return { ok: false, reason: `points[${idx}].${field} must be a non-empty string` };
      }
    }
    points.push({
      path,
      line: item.line,
      input: item.input.trim(),
      outcome: item.outcome.trim(),
      rule: item.rule.trim(),
    });
  }

  return { ok: true, points };
}

/**
 * Parse a file's unified diff patch and collect RIGHT-side line numbers.
 *
 * Returns:
 * - diffLines: sorted array of all line numbers present on the RIGHT side of diff hunks
 *              (both added '+' lines and context ' ' lines).
 * - changedLines: sorted array of added ('+') line numbers on the RIGHT side.
 */
function parsePatchRightLines(patch) {
  const diffLines = new Set();
  const changedLines = new Set();
  if (typeof patch !== 'string' || !patch.trim()) {
    return { diffLines: [], changedLines: [] };
  }

  let newLine = null;
  for (const rawLine of patch.split(/\r?\n/)) {
    const hunkMatch = rawLine.match(/^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
    if (hunkMatch) {
      newLine = Number.parseInt(hunkMatch[1], 10);
      continue;
    }
    if (newLine === null) {
      continue;
    }
    if (rawLine.startsWith('+')) {
      diffLines.add(newLine);
      changedLines.add(newLine);
      newLine += 1;
    } else if (rawLine.startsWith(' ')) {
      diffLines.add(newLine);
      newLine += 1;
    } else if (rawLine.startsWith('-')) {
      // Deletion only advances old-file line numbers.
    } else if (rawLine.startsWith('\\')) {
      // "\ No newline at end of file" does not advance line numbers.
    }
  }

  return {
    diffLines: Array.from(diffLines).sort((a, b) => a - b),
    changedLines: Array.from(changedLines).sort((a, b) => a - b),
  };
}

function nearestLine(target, candidates) {
  if (!Array.isArray(candidates) || candidates.length === 0) {
    return null;
  }
  let best = candidates[0];
  let bestDist = Math.abs(best - target);
  for (let idx = 1; idx < candidates.length; idx += 1) {
    const candidate = candidates[idx];
    const dist = Math.abs(candidate - target);
    if (dist < bestDist || (dist === bestDist && candidate < best)) {
      best = candidate;
      bestDist = dist;
    }
  }
  return best;
}

function resolveDiffLine(requestedLine, patchInfo) {
  if (!patchInfo || patchInfo.diffLines.length === 0) {
    return { line: null, remapped: false };
  }
  if (patchInfo.diffLines.includes(requestedLine)) {
    return { line: requestedLine, remapped: false };
  }
  const pool =
    patchInfo.changedLines.length > 0 ? patchInfo.changedLines : patchInfo.diffLines;
  const snapped = nearestLine(requestedLine, pool);
  return { line: snapped, remapped: snapped !== requestedLine };
}

function formatPointBody(point, resolvedLine, remapped) {
  const locationSuffix =
    remapped && resolvedLine !== null
      ? ` *(nearest changed line in diff: ${resolvedLine})*`
      : '';
  return [
    USER_REVIEW_MARKER,
    `**Location:** \`${point.path}:${point.line}\`${locationSuffix}`,
    `**Input:** ${point.input}`,
    `**What happens:** ${point.outcome}`,
    `**Rule broken:** ${point.rule}`,
  ].join('\n');
}

async function listAll(github, method, params) {
  if (typeof github.paginate === 'function') {
    return github.paginate(method, params);
  }
  const response = await method(params);
  return Array.isArray(response) ? response : (response && response.data) || [];
}

async function hasExistingReviewForHead({
  github: rawGithub,
  core,
  owner,
  repo,
  pullNumber,
  headSha,
}) {
  if (!headSha) {
    return false;
  }
  const github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  const expectedHeadTag = headMarker(headSha);

  const reviews = await listAll(github, github.rest.pulls.listReviews, {
    owner,
    repo,
    pull_number: pullNumber,
    per_page: 100,
  });
  for (const review of reviews) {
    if (!isPublishedUserReview(review)) {
      continue;
    }
    if (review.commit_id === headSha || review.body.includes(expectedHeadTag)) {
      return true;
    }
  }

  if (github.rest.pulls && typeof github.rest.pulls.listReviewComments === 'function') {
    const reviewComments = await listAll(github, github.rest.pulls.listReviewComments, {
      owner,
      repo,
      pull_number: pullNumber,
      per_page: 100,
    });
    for (const comment of reviewComments) {
      if (!isPublishedUserReview(comment)) {
        continue;
      }
      if (comment.commit_id === headSha || comment.original_commit_id === headSha) {
        return true;
      }
    }
  }

  const issueComments = await listAll(github, github.rest.issues.listComments, {
    owner,
    repo,
    issue_number: pullNumber,
    per_page: 100,
  });
  for (const comment of issueComments) {
    if (isPublishedUserReview(comment) && comment.body.includes(expectedHeadTag)) {
      return true;
    }
  }

  return false;
}

async function postUserReview({
  github: rawGithub,
  core,
  owner,
  repo,
  pullNumber,
  headSha,
  rawOutput,
  reviewModel = '',
  files = [],
  log = console.log,
}) {
  const github = await ensureRateLimitWrapped({ github: rawGithub, core, env: process.env });
  const alreadyReviewed = await hasExistingReviewForHead({
    github,
    core,
    owner,
    repo,
    pullNumber,
    headSha,
  });
  if (alreadyReviewed) {
    const message = `Skipping user review: PR #${pullNumber} already has a review for commit ${headSha}.`;
    log(message);
    return { posted: false, reason: 'already_reviewed', message };
  }

  const validation = parseReviewPayload(rawOutput);
  if (!validation.ok) {
    const message = `Skipping user review: malformed JSON (${validation.reason}).`;
    log(message);
    return { posted: false, reason: 'malformed_json', message };
  }

  const { points } = validation;
  const tagParts = [USER_REVIEW_MARKER, headMarker(headSha)];
  const modelTag = modelMarker(reviewModel);
  if (modelTag) {
    tagParts.push(modelTag);
  }
  const tagBlock = tagParts.join('\n');

  if (points.length === 0) {
    const body = `No problems found.\n\n${tagBlock}`;
    await github.rest.issues.createComment({
      owner,
      repo,
      issue_number: pullNumber,
      body,
    });
    const message = `Posted user review comment (no problems found) on PR #${pullNumber}.`;
    log(message);
    return { posted: true, kind: 'comment', pointCount: 0, message };
  }

  const patchByPath = new Map();
  for (const file of files) {
    if (!file || typeof file.filename !== 'string') {
      continue;
    }
    const normalized = normalizePath(file.filename);
    if (normalized) {
      patchByPath.set(normalized, parsePatchRightLines(file.patch || ''));
    }
  }

  const comments = [];
  const unattached = [];
  for (const point of points) {
    const patchInfo = patchByPath.get(point.path);
    const { line: resolvedLine, remapped } = resolveDiffLine(point.line, patchInfo);
    if (resolvedLine === null) {
      unattached.push(formatPointBody(point, null, false));
      continue;
    }
    comments.push({
      path: point.path,
      line: resolvedLine,
      side: 'RIGHT',
      body: formatPointBody(point, resolvedLine, remapped),
    });
  }

  const bodyLines = [
    `User review found ${points.length} ${points.length === 1 ? 'point' : 'points'}.`,
  ];
  if (unattached.length > 0) {
    bodyLines.push('', ...unattached);
  }
  bodyLines.push('', tagBlock);

  const reviewParams = {
    owner,
    repo,
    pull_number: pullNumber,
    commit_id: headSha,
    event: 'COMMENT',
    body: bodyLines.join('\n'),
  };
  if (comments.length > 0) {
    reviewParams.comments = comments;
  }

  await github.rest.pulls.createReview(reviewParams);
  const message = `Posted user review with ${points.length} point(s) on PR #${pullNumber}.`;
  log(message);
  return {
    posted: true,
    kind: 'review',
    pointCount: points.length,
    inlineCount: comments.length,
    message,
  };
}

module.exports = {
  MAX_POINTS,
  REVIEW_PUBLISHER,
  USER_REVIEW_MARKER,
  formatPointBody,
  hasExistingReviewForHead,
  headMarker,
  modelMarker,
  nearestLine,
  normalizePath,
  parsePatchRightLines,
  parseReviewPayload,
  postUserReview,
  resolveDiffLine,
};
