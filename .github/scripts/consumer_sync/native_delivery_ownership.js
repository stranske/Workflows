'use strict';

const LMS = 'stranske/learning-management-system';
const STABLE = 'sync/workflows-delivery';
const MARKER = '<!-- workflows-native-no-impact-delivery/v1 -->';

const trailers = [
  /^Native no-impact producer run: [1-9][0-9]*$/,
  /^Native no-impact producer attempt: [1-9][0-9]*$/,
  /^Native no-impact source receipt run: [1-9][0-9]*$/,
  /^Native no-impact archive SHA256: [a-f0-9]{64}$/,
  /^Native no-impact ownership policy SHA256: [a-f0-9]{64}$/,
];

function classifyNativeDelivery({ head, body, commit }) {
  if (!/^[a-f0-9]{40}$/.test(head || '') || typeof body !== 'string'
      || commit?.sha !== head || typeof commit.commit?.message !== 'string'
      || !commit.commit.message.trim() || typeof commit.commit.verification?.verified !== 'boolean'
      || typeof commit.commit.verification.reason !== 'string'
      || ['', 'missing', 'unknown'].includes(commit.commit.verification.reason)) return 'unreadable';

  const markerCount = body.split(MARKER).length - 1;
  const observed = commit.commit.message.split(/\r?\n/).filter(line => /^Native no-impact\b/i.test(line.trim()));
  if (!markerCount && !observed.length) return 'ordinary';
  if (markerCount !== 1 || observed.length !== trailers.length
      || trailers.some(rule => observed.filter(line => rule.test(line)).length !== 1)
      || commit.commit.verification?.verified !== true || commit.commit.verification.reason !== 'valid') {
    return 'conflict';
  }
  return 'native';
}

// The dispatch step supplies its existing createTokenAwareRetry client so
// ownership reads use the same credential and rate-limit handling as dispatch.
async function readContinuationOwnership({ withRetry, continuation }) {
  const { pr: number, head_sha: head, branch } = continuation;
  if (!Number.isSafeInteger(number) || number <= 0 || branch !== STABLE
      || !/^[a-f0-9]{40}$/.test(head || '')) return { ownership: 'unreadable' };

  const [owner, repo] = LMS.split('/');
  const repoArgs = { owner, repo };
  const read = async fn => (await withRetry(fn)).data;
  const matches = pull => pull?.number === number && pull.head?.sha === head && pull.head.ref === STABLE
    && pull.head.repo?.full_name === LMS && pull.base?.repo?.full_name === LMS && pull.base.ref === 'main';
  const pull = await read(client => client.rest.pulls.get({ ...repoArgs, pull_number: number }));
  if (!matches(pull) || !['open', 'closed'].includes(pull.state)) return { ownership: 'unreadable' };

  const open = await read(client => client.rest.pulls.list({
    ...repoArgs, state: 'open', head: owner + ':' + STABLE, per_page: 100,
  }));
  const refs = await read(client => client.rest.git.listMatchingRefs({
    ...repoArgs, ref: 'heads/' + STABLE,
  }));
  if (!Array.isArray(open) || !Array.isArray(refs) || refs.some(ref => typeof ref?.ref !== 'string')) {
    return { ownership: 'unreadable' };
  }
  const stable = refs.filter(ref => ref?.ref === 'refs/heads/' + STABLE);
  const expectedOpen = pull.state === 'open';
  // A closed intent must not displace a live successor or a signed orphan.
  if (stable.length > 1 || (stable.length && stable[0]?.object?.sha !== head)
      || (expectedOpen && (stable.length !== 1 || open.length !== 1 || !matches(open[0])
        || open[0].state !== 'open' || open[0].body !== pull.body))
      || (!expectedOpen && open.length)) return { ownership: 'conflict' };

  const commit = await read(client => client.rest.repos.getCommit({ ...repoArgs, ref: head }));
  const ownership = classifyNativeDelivery({ head, body: pull.body, commit });
  return { ownership, pull, commit };
}

module.exports = { LMS, STABLE, MARKER, classifyNativeDelivery, readContinuationOwnership };
