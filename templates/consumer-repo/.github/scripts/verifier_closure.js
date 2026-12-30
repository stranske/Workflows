'use strict';

const { createHash } = require('crypto');
const { ensureRateLimitWrapped } = require('./github-rate-limited-wrapper.js');
const {
  extractClosingIssueNumbersFromText,
  hasBoundGeneratedSyncContext,
  hasBoundVerifierCorpusHarvestContext,
  hasTrustedDependencyRepairPromotionContext,
} = require('./source_context.js');

// Default release publishers: consumers using GITHUB_TOKEN open release PRs as
// github-actions[bot], while maint-61-release-please.yml uses WORKFLOWS_APP_ID
// (agents-workflows-bot[bot]). When RELEASE_PLEASE_AUTHOR is set, only that
// configured login is trusted.
const DEFAULT_RELEASE_PLEASE_AUTHORS = new Set([
  'github-actions[bot]',
  'agents-workflows-bot[bot]',
]);

function normalizeRepoName(value) {
  return String(value || '').trim().toLowerCase();
}

function isTrustedReleasePleaseAuthor(pull) {
  const author = String(pull?.user?.login || '').trim().toLowerCase();
  if (!author) {
    return false;
  }
  const configuredAuthor = String(process.env.RELEASE_PLEASE_AUTHOR || '').trim().toLowerCase();
  if (configuredAuthor) {
    return author === configuredAuthor;
  }
  return DEFAULT_RELEASE_PLEASE_AUTHORS.has(author);
}

function isNonIssueAutomationPull(pull, repository) {
  if (
    hasBoundGeneratedSyncContext(pull)
    || hasTrustedDependencyRepairPromotionContext(pull)
    || hasBoundVerifierCorpusHarvestContext(pull)
  ) {
    return true;
  }
  const branch = String(pull?.head?.ref || '').trim().toLowerCase();
  if (!branch.startsWith('release-please--branches--')) {
    return false;
  }
  if (!isTrustedReleasePleaseAuthor(pull)) {
    return false;
  }
  const expectedRepo = normalizeRepoName(repository);
  const headRepo = normalizeRepoName(pull?.head?.repo?.full_name);
  const baseRepo = normalizeRepoName(pull?.base?.repo?.full_name);
  if (!/^[^/\s]+\/[^/\s]+$/.test(baseRepo) || headRepo !== baseRepo) {
    return false;
  }
  if (expectedRepo && headRepo !== expectedRepo) {
    return false;
  }
  return true;
}

function openPullTargetsIssue(pull, issueNum, repository) {
  if (isNonIssueAutomationPull(pull, repository)) {
    return false;
  }
  const bodyText = String(pull?.body || '');
  const closingOptions = repository ? { repository } : {};
  for (const match of bodyText.matchAll(/<!--\s*meta:issue:([0-9]+)\s*-->/gi)) {
    if (Number.parseInt(match[1], 10) === issueNum) {
      return true;
    }
  }
  const closingTargets = new Set([
    ...extractClosingIssueNumbersFromText(bodyText, closingOptions),
    ...extractClosingIssueNumbersFromText(pull?.title || '', closingOptions),
  ]);
  if (closingTargets.has(issueNum)) {
    return true;
  }
  const branch = String(pull?.head?.ref || '');
  const branchMatch = branch.match(/issue-#?([0-9]+)/i)
    || branch.match(/-issue-#([0-9]+)(?:$|[^0-9])/i);
  if (branchMatch && Number.parseInt(branchMatch[1], 10) === issueNum) {
    return true;
  }
  return false;
}

function sourceHash(markdown) {
  return createHash('sha256').update(markdown || '').digest('hex');
}

function closureDecision({ verdict, mergeSha, plan, result, ci, currentBody, openSiblingPullRequest }) {
  const refuse = reason => ({ rule: null, reason });
  if (!/^[a-f0-9]{40}$/.test(mergeSha || '')) return refuse('invalid-merge-sha');
  if (!plan || plan.head_sha !== mergeSha || plan.source_hash !== sourceHash(currentBody)) {
    return refuse('stale-source-plan');
  }
  const exactCi = Array.isArray(ci) && ci.length > 0
    && ci.every(run => run.head_sha === mergeSha);
  const greenCi = exactCi && ci.every(run => run.conclusion === 'success' && !run.error_category);
  if (verdict === 'PASS') {
    if (openSiblingPullRequest) return refuse('open-sibling-pull-request');
    if (!exactCi) return refuse('pass-without-ci');
    if (!greenCi) return refuse('pass-ci-not-successful');
    return { rule: 'verifier-pass', reason: 'verifier-pass' };
  }
  if (verdict !== 'UNVERIFIABLE_INPUT') return refuse(`verdict-${verdict}`);
  if (!plan || !result || plan.head_sha !== mergeSha || result.head_sha !== mergeSha
      || plan.issue_number !== result.issue_number || plan.repository !== result.repository
      || result.pr_number !== plan.pr_number
      || plan.source_hash !== sourceHash(currentBody) || result.source_hash !== plan.source_hash) {
    return refuse('missing-or-stale-gate');
  }
  // Empty, stale, partial or failed command sets do not establish gate PASS.
  const commands = plan.commands;
  if (!Array.isArray(commands) || !Array.isArray(result.results)
      || result.results.length !== commands.length) return refuse('incomplete-gate');
  const gateSource = commands.length ? 'acceptance-commands' : 'required-ci';
  if (!commands.length && (plan.gate_source !== gateSource || result.gate_source !== gateSource)) {
    return refuse('gate: no commands');
  }
  if (!commands.every((command, i) => result.results[i].command === command.command
      && result.results[i].criterion === command.criterion && result.results[i].exit_code === 0)) {
    return refuse('gate-command-failed-or-changed');
  }
  if (!greenCi) return refuse('gate-ci-missing-stale-or-not-successful');
  return { rule: 'unverifiable-input+gate+ci', reason: 'unverifiable-input+gate+ci', gate_source: gateSource };
}

function closingRule(input) {
  return closureDecision(input).rule;
}

async function hasOpenSiblingPullRequest({
  github, owner, repo, issueNumber, excludingPrNumber,
}) {
  const issueNum = Number(issueNumber);
  if (!Number.isFinite(issueNum) || issueNum <= 0) {
    return false;
  }
  const iterator = github.paginate.iterator(github.rest.pulls.list, {
    owner, repo, state: 'open', per_page: 50,
  });
  for await (const page of iterator) {
    for (const pull of page.data || []) {
      if (pull.number === excludingPrNumber) {
        continue;
      }
      if (openPullTargetsIssue(pull, issueNum, `${owner}/${repo}`)) {
        return true;
      }
    }
  }
  return false;
}

async function closeVerifiedSources({ github, context, core, verdict, mergeSha, prNumber, plans, results, ci }) {
  github = await ensureRateLimitWrapped({ github });
  const { data: pr } = await github.rest.pulls.get({ ...context.repo, pull_number: prNumber });
  if (!pr.merged || pr.merge_commit_sha !== mergeSha) throw new Error('Merged target changed or unavailable');
  const closed = [];
  for (const plan of plans) {
    const report = (outcome, reason) => (core?.info || console.log)(
      `${context.repo.owner}/${context.repo.repo}#${plan.issue_number}: ${outcome} — ${reason}`);
    if (plan.repository !== `${context.repo.owner}/${context.repo.repo}` || plan.pr_number !== prNumber) {
      report('kept open', 'source-pr-mismatch');
      continue;
    }
    if (plan.plan_error) {
      report('kept open', 'closure-plan-unavailable');
      continue;
    }
    let issue;
    try {
      ({ data: issue } = await github.rest.issues.get({ ...context.repo, issue_number: plan.issue_number }));
    } catch {
      report('kept open', 'source-issue-unavailable');
      continue;
    }
    if (issue.pull_request || issue.state === 'closed') {
      report('unchanged', issue.pull_request ? 'linked-item-is-pr' : 'already-closed');
      continue;
    }
    let openSiblingPullRequest = false;
    if (verdict === 'PASS') {
      try {
        openSiblingPullRequest = await hasOpenSiblingPullRequest({
          github,
          owner: context.repo.owner,
          repo: context.repo.repo,
          issueNumber: plan.issue_number,
          excludingPrNumber: prNumber,
        });
      } catch (error) {
        core?.warning?.(
          `Open sibling pull request search failed for #${plan.issue_number}: ${error.message}`);
        report('kept open', 'open-sibling-pull-request-search-failed');
        continue;
      }
    }
    const { rule, reason, gate_source: gateSource } = closureDecision({ verdict, mergeSha, plan,
      result: results.find(r => r.issue_number === plan.issue_number), ci, currentBody: issue.body,
      openSiblingPullRequest });
    if (!rule) {
      report('kept open', reason);
      continue;
    }
    await github.rest.issues.createComment({ ...context.repo, issue_number: plan.issue_number,
      body: `Verification closure rule: **${rule}**. PR #${prNumber}, merge commit \`${mergeSha}\`, verdict **${verdict}**. `
        + (verdict === 'PASS' ? 'The verifier and every configured merge CI workflow passed.'
          : `Deterministic gate passed (gate_source=${gateSource}) on this merge commit and every configured CI workflow is green. The provider verdict remains UNVERIFIABLE_INPUT.`) });
    await github.rest.issues.update({ ...context.repo, issue_number: plan.issue_number, state: 'closed', state_reason: 'completed' });
    closed.push(plan.issue_number);
    report('closed', reason + (gateSource ? `; gate_source=${gateSource}` : ''));
  }
  return closed;
}

module.exports = {
  sourceHash, closingRule, closureDecision, closeVerifiedSources, hasOpenSiblingPullRequest,
};