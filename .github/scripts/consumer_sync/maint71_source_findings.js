'use strict';

// Owner decision, 2027-01-01: an automatic reviewer's finding on a delivered file that is the same as
// in Workflows is a fault of the source, not of the delivery. It is recorded in a Workflows issue and
// its thread is resolved, so the delivery goes on. Everything that cannot be confirmed keeps blocking:
// a comment by a person, a file that differs from the source, a private receiver, an unreadable answer.

const crypto = require('crypto');

const HEADS = ['sync/workflows-candidate', 'sync/workflows-delivery'];
const LABELS = ['sync', 'automated'];
const REPLY_MARKER = '<!-- sync-source-finding:v1 -->';
const MAX_QUOTE = 1500;
const MAX_BODY = 55000;
const SHA = /^[0-9a-f]{40}$/;

const pathMarker = (path) =>
  `<!-- sync-source-findings:v1 path=${crypto.createHash('sha256').update(path).digest('hex').slice(0, 16)} -->`;
const lower = (values) => new Set([...values].map((value) => String(value || '').toLowerCase()).filter(Boolean));

function deliverySource(body) {
  const found = String(body || '').match(/<!-- workflows-consumer-sync:v1 (\{[^\n]*\}) -->/);
  try {
    const sha = String(JSON.parse(found[1]).source_sha || '').toLowerCase();
    return SHA.test(sha) ? sha : '';
  } catch {
    return '';
  }
}

// The quote must not notify anybody, hide text, or start a deliberate-break command line.
function quote(text) {
  const clean = String(text || '').replace(/<!--[\s\S]*?(?:-->|$)/g, '').replace(/@(?=\w)/g, '@\u200b')
    .replace(/(deliberate-break):/gi, '$1').trim();
  const short = clean.length > MAX_QUOTE ? `${clean.slice(0, MAX_QUOTE)} […]` : clean;
  return short.split('\n').map((line) => `> ${line}`.trimEnd()).join('\n');
}

const named = (sources) => sources.map((source) => `\`${source}\``).join(' and ');
const entry = (item) => `### Reported on ${item.repository}#${item.pr}\n\n${quote(item.body)}\n\n`
  + `Source: ${named(item.sources)} at ${item.ref.slice(0, 12)}\nEvidence: ${item.url}\n`;

function issueBody(path, items) {
  const names = named([...new Set(items.flatMap((item) => item.sources))]);
  return [
    pathMarker(path), '<!-- workflow-source:local_request -->', '',
    '## Why (verified evidence)', '',
    `Automatic reviewers of the template deliveries report the faults below in \`${path}\`. The delivered file is the`,
    `same as ${names} in this repository, so the fault is here. The findings no longer block the deliveries; this`,
    'issue is where they get fixed. Several receivers can report one fault in different words.', '',
    '## Tasks', '',
    `- [ ] Check each finding against ${names} on the current main branch. It may be fixed already.`,
    `- [ ] Fix every finding that is right in ${names}, and keep identical copies identical.`,
    '- [ ] For each one, add a test that fails without the fix.',
    '- [ ] In the pull request, list the findings that are wrong or already fixed, each with its reason.', '',
    '## Acceptance Criteria', '',
    '- Named gate: the new tests pass, in `node --test .github/scripts/__tests__/*.test.js` for JavaScript or in',
    '  `python3 -m pytest -q tests/` for Python and workflow files.',
    '- Deliberate break, then revert: put one reported fault back, see its test fail, and revert.',
    '- Every finding below is fixed, or is answered in the pull request.', '',
    '## Non-Goals', '',
    '- Do not edit a generated delivery or its `sync/workflows-*` branch. The next delivery carries the fix.',
    '- Do not change other delivered files.',
    '- No scaffolding or TODO-only changes.', '',
    '## Findings', '',
    ...items.map(entry),
  ].join('\n');
}

const COMMENTS = 'comments(first:50){pageInfo{hasNextPage} nodes{url body author{__typename login}}}';
const THREADS = `query($owner:String!,$repo:String!){repository(owner:$owner,name:$repo){isPrivate
  ${HEADS.map((head, index) => `head${index}:pullRequests(first:2,states:OPEN,headRefName:"${head}"){...deliveries}`).join(' ')}}}
  fragment deliveries on PullRequestConnection{nodes{number headRefOid body isCrossRepository author{login}
    reviewThreads(first:100){pageInfo{hasNextPage} nodes{id path isResolved isOutdated
      ${COMMENTS}}}}}`;

async function fileSourceFindings({ github, core, source, receivers, reviewerLogins, trustedActors, dryRun = false,
  withRetry = (call) => call(github) }) {
  const [owner, repo] = source.split('/');
  const reviewers = lower(reviewerLogins);
  const actors = lower(trustedActors);
  const report = { active: 0, filed: 0, left: {}, issues: [] };
  const leave = (reason, count = 1) => { report.left[reason] = (report.left[reason] || 0) + count; };
  const trees = new Map();

  const byReviewer = (comment) => comment.author?.__typename === 'Bot'
    && reviewers.has(comment.author.login.toLowerCase());
  // The automation writes as the owner's account, so only this step's own answer is recognised.
  const ownReply = (comment) => actors.has(String(comment.author?.login || '').toLowerCase())
    && String(comment.body).startsWith(REPLY_MARKER);
  const onlyReviewer = ({ nodes, pageInfo }) => nodes.length > 0 && !pageInfo.hasNextPage && byReviewer(nodes[0])
    && nodes.every((comment) => byReviewer(comment) || ownReply(comment));

  // Blob → paths of one Workflows commit. Only main and its ancestors count as the source.
  const sourceBlobs = async (ref) => {
    if (trees.has(ref)) return trees.get(ref);
    const { data: span } = await withRetry((client) => client.rest.repos.compareCommitsWithBasehead({
      owner, repo, basehead: `${ref}...main`, per_page: 1 }));
    let blobs = null;
    if (['ahead', 'identical'].includes(span.status)) {
      const { data } = await withRetry((client) => client.rest.git.getTree({ owner, repo, tree_sha: ref, recursive: 'true' }));
      if (data.truncated === false) {
        blobs = new Map();
        for (const file of data.tree) {
          if (file.type === 'blob') blobs.set(file.sha, [...(blobs.get(file.sha) || []), file.path]);
        }
      }
    }
    trees.set(ref, blobs);
    return blobs;
  };

  const found = [];
  for (const receiver of receivers) {
    const [receiverOwner, receiverRepo] = receiver.split('/');
    try {
      const data = await withRetry((client) => client.graphql(THREADS, { owner: receiverOwner, repo: receiverRepo }));
      for (const pr of HEADS.flatMap((_, index) => data.repository[`head${index}`].nodes)) {
        const active = pr.reviewThreads.nodes.filter((thread) => !thread.isResolved && !thread.isOutdated);
        report.active += active.length;
        if (!active.length) continue;
        if (data.repository.isPrivate !== false) { leave('private receiver', active.length); continue; }
        if (pr.isCrossRepository || !actors.has(String(pr.author?.login || '').toLowerCase())) {
          leave('not a trusted delivery', active.length); continue;
        }
        if (pr.reviewThreads.pageInfo.hasNextPage) { leave('too many threads to read', active.length); continue; }
        const ref = deliverySource(pr.body);
        const blobs = ref && await sourceBlobs(ref);
        if (!blobs) { leave('source commit not confirmed', active.length); continue; }
        for (const thread of active) {
          const comments = thread.comments.nodes;
          if (!onlyReviewer(thread.comments)) {
            leave('a person takes part'); continue;
          }
          const { repository } = await withRetry((client) => client.graphql(
            'query($owner:String!,$repo:String!,$file:String!){repository(owner:$owner,name:$repo){object(expression:$file){oid}}}',
            { owner: receiverOwner, repo: receiverRepo, file: `${pr.headRefOid}:${thread.path}` }));
          const sources = blobs.get(repository.object?.oid);
          if (!sources) { leave('file differs from the source'); continue; }
          found.push({ repository: receiver, pr: pr.number, thread: thread.id, path: thread.path, sources, ref,
            body: comments[0].body, url: comments[0].url,
            replied: comments.some(ownReply) });
        }
      }
    } catch (error) {
      leave(`unreadable: ${receiver}`);
      core.warning(`Findings of ${receiver} not read: ${error.message || error}`);
    }
  }

  const byPath = new Map();
  for (const item of found) byPath.set(item.path, [...(byPath.get(item.path) || []), item]);
  const open = byPath.size ? await withRetry((client) => client.paginate(client.rest.issues.listForRepo, {
    owner, repo, state: 'open', labels: LABELS.join(','), per_page: 100 })) : [];
  for (const [path, items] of byPath) {
    try {
      const mine = open.filter((issue) => String(issue.body || '').includes(pathMarker(path)));
      const recorded = (item) => mine.find((issue) => issue.body.includes(`Evidence: ${item.url}\n`));
      // What does not fit into one issue keeps blocking until the next run opens another.
      let fresh = items.filter((item) => !recorded(item));
      while (fresh.length > 1 && issueBody(path, fresh).length > MAX_BODY) fresh = fresh.slice(0, -1);
      if (fresh.length && !dryRun) {
        // An agent at work read the body when it began, so later findings get an issue of their own.
        const added = `\n${fresh.map(entry).join('\n')}`;
        const target = mine.find((issue) => issue.body.length + added.length < MAX_BODY && !issue.labels.some((label) =>
          /^(agents?:(?!formatted)|status:)/.test(label.name || label)));
        if (target) {
          const body = `${target.body.trimEnd()}\n${added}`;
          await withRetry((client) => client.rest.issues.update({ owner, repo, issue_number: target.number, body }));
          target.body = body;
        } else {
          const body = issueBody(path, fresh);
          const { data } = await withRetry((client) => client.rest.issues.create({ owner, repo,
            title: `Delivery review findings on \`${path}\``, body,
            labels: [...LABELS, 'priority:normal'] }));
          mine.push({ number: data.number, body, labels: [] });
        }
      }
      for (const item of items) {
        if (dryRun) { report.filed += 1; continue; }
        const issue = recorded(item);
        if (!issue) { leave('no room in the issue yet'); continue; }
        if (!item.replied) {
          await withRetry((client) => client.graphql(
            'mutation($thread:ID!,$body:String!){addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:$thread,body:$body}){comment{id}}}',
            { thread: item.thread, body: `${REPLY_MARKER}\nThis file is the same as in ${source}, so the finding is recorded there: ${source}#${issue.number}. It does not block this delivery unless somebody answers here.` }));
        }
        // Somebody may have answered since the first read.
        const { node } = await withRetry((client) => client.graphql(
          `query($thread:ID!){node(id:$thread){... on PullRequestReviewThread{${COMMENTS}}}}`, { thread: item.thread }));
        if (!onlyReviewer(node.comments)) { leave('answered meanwhile'); continue; }
        await withRetry((client) => client.graphql(
          'mutation($thread:ID!){resolveReviewThread(input:{threadId:$thread}){thread{isResolved}}}', { thread: item.thread }));
        report.filed += 1;
        if (!report.issues.includes(issue.number)) report.issues.push(issue.number);
      }
    } catch (error) {
      core.warning(`Findings on ${path} not filed; they keep blocking: ${error.message || error}`);
    }
  }
  const rest = report.active - report.filed;
  core.info(`Review findings on open deliveries: ${report.active} active, ${report.filed} ${dryRun ? 'can be filed' : 'filed'}, `
    + `${rest} still blocking ${JSON.stringify(report.left)}; issues ${report.issues.map((n) => `#${n}`).join(', ') || 'none'}`);
  return report;
}

module.exports = { fileSourceFindings, deliverySource, issueBody, pathMarker, quote, REPLY_MARKER };
