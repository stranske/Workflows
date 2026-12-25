'use strict';

const fs = require('node:fs');
const { createTokenAwareRetry } = require('../github-api-with-retry');
const { parseDeliveryRecord } = require('../sync_pr_lease_contract');
const { isTrustedGeneratedDeliveryPr } = require('./sync_pr_merge_contract');

const DAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const DAY_NAME_TO_INDEX = {
  sun: 0,
  sunday: 0,
  mon: 1,
  monday: 1,
  tue: 2,
  tuesday: 2,
  wed: 3,
  wednesday: 3,
  thu: 4,
  thursday: 4,
  fri: 5,
  friday: 5,
  sat: 6,
  saturday: 6,
};
const DEFAULT_SCHEDULE_CRON = '0 5 * * 1,4';
const TRUSTED_SYNC_ACTORS = ['stranske', 'stranske-automation-bot', 'github-actions[bot]'];

function pad2(value) {
  return String(value).padStart(2, '0');
}

function parseCronToken(token, min, max, isDow) {
  const [rangePart, stepPart] = String(token).trim().split('/');
  const step = stepPart === undefined ? 1 : Number(stepPart);
  if (!Number.isInteger(step) || step <= 0) {
    throw new Error(`Invalid cron step in "${token}"`);
  }
  const parseAtom = (raw) => {
    const lower = String(raw).trim().toLowerCase();
    if (isDow && Object.prototype.hasOwnProperty.call(DAY_NAME_TO_INDEX, lower)) {
      return DAY_NAME_TO_INDEX[lower];
    }
    if (!/^\d+$/.test(lower)) {
      throw new Error(`Invalid cron value "${raw}"`);
    }
    const num = Number(lower);
    if (isDow && num === 7) return 0;
    if (num < min || num > max) {
      throw new Error(`Cron value ${num} outside [${min}, ${max}]`);
    }
    return num;
  };
  let start = min;
  let end = max;
  if (rangePart !== '*') {
    if (rangePart.includes('-')) {
      const [rawStart, rawEnd] = rangePart.split('-');
      start = parseAtom(rawStart);
      end = parseAtom(rawEnd);
      if (isDow && end === 0 && start > 0) {
        end = 7;
      }
      if (end < start) {
        throw new Error(`Invalid cron range "${rangePart}"`);
      }
    } else {
      start = parseAtom(rangePart);
      end = stepPart === undefined ? start : max;
    }
  }
  const values = [];
  for (let current = start; current <= end; current += step) {
    values.push(isDow && current === 7 ? 0 : current);
  }
  return values;
}

function parseCronField(field, min, max, isDow = false) {
  const values = new Set();
  for (const token of String(field).split(',')) {
    for (const value of parseCronToken(token, min, max, isDow)) {
      values.add(value);
    }
  }
  return [...values].sort((a, b) => a - b);
}

function parseScheduleCron(cronExpr) {
  const fields = String(cronExpr || '').trim().split(/\s+/);
  if (fields.length !== 5) {
    throw new Error(`Expected 5-field cron expression, got "${cronExpr}"`);
  }
  const [minuteField, hourField, domField, monthField, dowField] = fields;
  if (domField !== '*' || monthField !== '*') {
    throw new Error(`Unsupported day-of-month/month cron fields in "${cronExpr}"`);
  }
  return {
    minutes: parseCronField(minuteField, 0, 59, false),
    hours: parseCronField(hourField, 0, 23, false),
    daysOfWeek: parseCronField(dowField, 0, 6, true),
  };
}

function nextScheduledRun(cronExpr = DEFAULT_SCHEDULE_CRON, now = new Date()) {
  const parsed = parseScheduleCron(cronExpr);
  const nowDate = now instanceof Date ? now : new Date(now);
  if (!Number.isFinite(nowDate.getTime())) {
    throw new Error(`Invalid timestamp: ${now}`);
  }
  const thresholdMs = Math.floor(nowDate.getTime() / 60000) * 60000 + 60000;
  const startUtcMidnight = Date.UTC(
    nowDate.getUTCFullYear(),
    nowDate.getUTCMonth(),
    nowDate.getUTCDate(),
  );
  const daySet = new Set(parsed.daysOfWeek);

  for (let dayOffset = 0; dayOffset <= 8; dayOffset += 1) {
    const dayStartMs = startUtcMidnight + dayOffset * 86400000;
    const dayDate = new Date(dayStartMs);
    if (!daySet.has(dayDate.getUTCDay())) {
      continue;
    }
    for (const hour of parsed.hours) {
      for (const minute of parsed.minutes) {
        const candidateMs = dayStartMs + (hour * 60 + minute) * 60000;
        if (candidateMs >= thresholdMs) {
          const candidate = new Date(candidateMs);
          const yyyy = candidate.getUTCFullYear();
          const mm = pad2(candidate.getUTCMonth() + 1);
          const dd = pad2(candidate.getUTCDate());
          const hh = pad2(candidate.getUTCHours());
          const min = pad2(candidate.getUTCMinutes());
          const dayName = DAY_NAMES[candidate.getUTCDay()];
          return {
            date: candidate,
            iso: `${yyyy}-${mm}-${dd}T${hh}:${min}:00Z`,
            label: `${dayName} ${yyyy}-${mm}-${dd} ${hh}:${min} UTC`,
          };
        }
      }
    }
  }
  throw new Error(`Unable to compute next scheduled run for cron "${cronExpr}"`);
}

function readScheduleCronFromWorkflow(workflowPath) {
  if (!workflowPath || !fs.existsSync(workflowPath)) {
    return DEFAULT_SCHEDULE_CRON;
  }
  const text = fs.readFileSync(workflowPath, 'utf8');
  const scheduleSection = text.match(/^on:\s*[\s\S]*?^\s+schedule:\s*\n([\s\S]*?)(?=^\s{2}[a-zA-Z0-9_-]+:|^\S)/m);
  const cronMatch = scheduleSection?.[1]?.match(/^\s*-\s*cron:\s*['"]?([^'"#\n]+)['"]?/m);
  return cronMatch ? cronMatch[1].trim() : DEFAULT_SCHEDULE_CRON;
}

async function hasOpenCampaignForSource({ withRetry, expectedCanaries = [], sourceCommit = '', planId = '' }) {
  const targetSource = String(sourceCommit || '').trim().toLowerCase();
  const targetPlan = String(planId || '').trim();
  if (!targetSource && !targetPlan) {
    return { open: false };
  }
  for (const repository of expectedCanaries) {
    const [owner, repo] = String(repository).split('/');
    if (!owner || !repo) continue;
    const prs = await withRetry((client) => client.paginate(client.rest.pulls.list, {
      owner,
      repo,
      state: 'open',
      head: `${owner}:sync/workflows-candidate`,
      per_page: 100,
    }));
    if (!Array.isArray(prs)) {
      throw new Error(`cadence_candidate_inventory_unknown:${repository}`);
    }
    for (const pr of prs) {
      if (
        pr.state !== 'open'
        || pr.draft === true
        || pr.head?.ref !== 'sync/workflows-candidate'
        || pr.head?.repo?.full_name !== repository
        || pr.base?.repo?.full_name !== repository
        || !isTrustedGeneratedDeliveryPr(pr, TRUSTED_SYNC_ACTORS)
      ) {
        continue;
      }
      const record = parseDeliveryRecord(pr.body || '');
      if (!record) continue;
      const recordSource = String(record.source_commit || '').trim().toLowerCase();
      const recordPlan = String(record.plan_id || '').trim();
      if ((targetSource && recordSource === targetSource) || (targetPlan && recordPlan === targetPlan)) {
        return {
          open: true,
          repository,
          pr_number: pr.number,
          plan_id: recordPlan,
          source_commit: recordSource,
        };
      }
    }
  }
  return { open: false };
}

async function evaluateCadenceGuard({
  eventName = '',
  phase = 'canary',
  dryRun = false,
  noImpactPreview = false,
  nativeScopeRunId = '',
  urgentReason = '',
  expectedPlanId = '',
  refreshKey = '',
  sourceCommit = '',
  planId = '',
  scheduleCron = DEFAULT_SCHEDULE_CRON,
  now = new Date(),
  hasOpenCampaign = null,
}) {
  const normalizedEvent = String(eventName || '').trim();
  const normalizedPhase = String(phase || '').trim() || 'canary';
  const isDryRun = dryRun === true || String(dryRun).trim().toLowerCase() === 'true';
  const isNoImpact = noImpactPreview === true || String(noImpactPreview).trim().toLowerCase() === 'true';
  const hasNativeReceipt = Boolean(String(nativeScopeRunId || '').trim());
  const trimmedUrgentReason = String(urgentReason || '').trim();
  const trimmedExpectedPlanId = String(expectedPlanId || '').trim();
  const trimmedRefreshKey = String(refreshKey || '').trim();
  const normalizedSource = String(sourceCommit || '').trim().toLowerCase();

  if (normalizedEvent !== 'workflow_dispatch') {
    return { allowed: true, reason: 'scheduled', urgent_reason: '' };
  }
  if (normalizedPhase === 'preview' || isDryRun || isNoImpact || hasNativeReceipt) {
    return { allowed: true, reason: 'preview', urgent_reason: trimmedUrgentReason };
  }
  if (normalizedPhase === 'promote') {
    return { allowed: true, reason: 'promote', urgent_reason: trimmedUrgentReason };
  }
  if (trimmedExpectedPlanId) {
    return {
      allowed: true,
      reason: 'open-campaign-expected-plan',
      urgent_reason: trimmedUrgentReason,
    };
  }
  if (trimmedRefreshKey) {
    return {
      allowed: true,
      reason: 'open-campaign-refresh-key',
      urgent_reason: trimmedUrgentReason,
    };
  }
  if (trimmedUrgentReason) {
    return {
      allowed: true,
      reason: 'urgent-reason',
      urgent_reason: trimmedUrgentReason,
    };
  }

  const campaign = typeof hasOpenCampaign === 'function'
    ? await hasOpenCampaign()
    : { open: false };
  if (campaign && campaign.open) {
    return {
      allowed: true,
      reason: 'open-campaign-pr',
      urgent_reason: '',
      campaign,
    };
  }

  const nextRun = nextScheduledRun(scheduleCron, now);
  const shortSha = normalizedSource ? normalizedSource.slice(0, 8) : 'unknown';
  const notice =
    `cadence: waiting for next scheduled Maint 68 run (${nextRun.label}); ` +
    `dispatched canary for new source commit ${shortSha} has no open campaign. ` +
    'Re-dispatch with -f urgent_reason="<reason>" only if this cannot wait.';
  return {
    allowed: false,
    reason: 'wait-for-schedule',
    urgent_reason: '',
    next_scheduled_run: nextRun.iso,
    next_scheduled_label: nextRun.label,
    notice,
  };
}

async function runCadenceGuard({
  env = process.env,
  core,
  github = null,
  withRetry = null,
  expectedCanaries = [],
  workflowPath = '',
  now = new Date(),
}) {
  const retry = withRetry
    || (github
      ? (await createTokenAwareRetry({
        github,
        core,
        env: {},
        tokenRegistry: { isInitialized: () => false },
        task: 'maint68-cadence-guard',
      })).withRetry
      : null);
  const scheduleCron = String(env.SCHEDULE_CRON || '').trim() || readScheduleCronFromWorkflow(workflowPath);
  const decision = await evaluateCadenceGuard({
    eventName: env.EVENT_NAME,
    phase: env.REQUESTED_PHASE,
    dryRun: env.DRY_RUN,
    noImpactPreview: env.NO_IMPACT_PREVIEW,
    nativeScopeRunId: env.NATIVE_SCOPE_RUN_ID,
    urgentReason: env.URGENT_REASON,
    expectedPlanId: env.EXPECTED_PLAN_ID,
    refreshKey: env.REFRESH_KEY,
    sourceCommit: env.SOURCE_COMMIT,
    planId: env.PLAN_ID,
    scheduleCron,
    now,
    hasOpenCampaign: () => hasOpenCampaignForSource({
      withRetry: retry,
      expectedCanaries,
      sourceCommit: env.SOURCE_COMMIT,
      planId: env.PLAN_ID,
    }),
  });

  if (!decision.allowed) {
    core.notice(decision.notice);
    await core.summary.addRaw(
      `### Maint 68 cadence hold\n\n${decision.notice}\n\nNext scheduled run: **${decision.next_scheduled_label}**\n`,
    ).write();
    core.setOutput('allowed', 'false');
    core.setOutput('reason', decision.reason);
    core.setOutput('next_scheduled_run', decision.next_scheduled_run);
    return decision;
  }

  if (decision.urgent_reason) {
    core.notice(`cadence: urgent dispatch allowed (${decision.reason}); urgent_reason=${decision.urgent_reason}`);
    await core.summary.addRaw(`### Urgent dispatch reason\n\n${decision.urgent_reason}\n`).write();
  }
  core.setOutput('allowed', 'true');
  core.setOutput('reason', decision.reason);
  return decision;
}

module.exports = {
  DEFAULT_SCHEDULE_CRON,
  evaluateCadenceGuard,
  hasOpenCampaignForSource,
  nextScheduledRun,
  parseScheduleCron,
  readScheduleCronFromWorkflow,
  runCadenceGuard,
};
