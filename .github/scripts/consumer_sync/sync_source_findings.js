'use strict';

// Owner decision, 2027-01-01: an automatic reviewer's finding on a delivered file that is the same as
// in Workflows is a fault of the source, not of the delivery. It is recorded in a Workflows issue and
// its thread is resolved, so the delivery goes on. Everything that cannot be confirmed keeps blocking:
// a comment by a person, a file that differs from the source, a private receiver, an unreadable answer.

const crypto = require('crypto');

const HEADS = ['sync/workflows-candidate', 'sync/workflows-delivery'];
const LABELS = ['sync', 'automated'];
const MANIFEST_PATH = '.github/sync-manifest.yml';
const COPY_SYNCED_SECTIONS = new Set([
  'workflows', 'prompts', 'scripts', 'codex_config', 'copilot_config',
  'templates', 'actions', 'docs', 'llm_config', 'git_config',
  'issue_templates', 'user_docs',
]);
const ROOT_SOURCE_SECTIONS = new Set(['scripts', 'templates']);
const ALLOWED_SOURCE_TREES = new Set(['root', 'template']);
const ALLOWED_SYNC_MODES = new Set(['sync', 'create_only']);
const REPLY_MARKER = '<!-- sync-source-finding:v1 -->';
const MAX_QUOTE = 1500;
const MAX_BODY = 55000;
const SHA = /^[0-9a-f]{40}$/;
const REPO_RE = /^[a-z0-9_.-]+\/[a-z0-9_.-]+$/;

const pathMarker = (path) =>
  `<!-- sync-source-findings:v1 path=${crypto.createHash('sha256').update(path).digest('hex').slice(0, 16)} -->`;
const lower = (values) => new Set([...values].map((value) => String(value || '').toLowerCase()).filter(Boolean));

function isSafeRelativePath(value) {
  if (typeof value !== 'string' || !value || value.startsWith('/') || value.endsWith('/')
    || value.includes('\\') || value.includes('\0') || value.includes('//')) return false;
  return value.split('/').every((part) => Boolean(part) && part !== '.' && part !== '..');
}

function parseYamlScalar(raw) {
  const trimmed = String(raw || '').trim();
  if (!trimmed || trimmed.startsWith('#')) return '';
  const doubleQuoted = trimmed.match(/^"((?:[^"\\]|\\.)*)"(?:\s+#.*)?$/);
  if (doubleQuoted) return doubleQuoted[1].replace(/\\(["\\])/g, '$1');
  const singleQuoted = trimmed.match(/^'((?:[^']|'')*)'(?:\s+#.*)?$/);
  if (singleQuoted) return singleQuoted[1].replace(/''/g, "'");
  return trimmed.replace(/\s+#.*$/, '').trim();
}

function unwrapDelimited(raw, open, close) {
  const trimmed = String(raw || '').trim();
  if (!trimmed.startsWith(open)) return null;
  let quoteChar = '';
  let depth = 0;
  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i];
    if (quoteChar) {
      if (quoteChar === '"' && ch === '\\' && i + 1 < trimmed.length) { i += 1; continue; }
      if (quoteChar === "'" && ch === "'" && trimmed[i + 1] === "'") { i += 1; continue; }
      if (ch === quoteChar) quoteChar = '';
      continue;
    }
    if (ch === '"' || ch === "'") { quoteChar = ch; continue; }
    if (ch === open) { depth += 1; continue; }
    if (ch === close) {
      depth -= 1;
      if (depth === 0) {
        const rest = trimmed.slice(i + 1).trim();
        if (rest && !rest.startsWith('#')) return null;
        return trimmed.slice(1, i);
      }
    }
  }
  return null;
}

function splitTopLevelCommas(text) {
  const items = [];
  let current = '';
  let quoteChar = '';
  let braceDepth = 0;
  let bracketDepth = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoteChar) {
      current += ch;
      if (quoteChar === '"' && ch === '\\' && i + 1 < text.length) {
        i += 1;
        current += text[i];
      } else if (quoteChar === "'" && ch === "'" && text[i + 1] === "'") {
        i += 1;
        current += text[i];
      } else if (ch === quoteChar) {
        quoteChar = '';
      }
      continue;
    }
    if (ch === '"' || ch === "'") { quoteChar = ch; current += ch; continue; }
    if (ch === '{') { braceDepth += 1; current += ch; continue; }
    if (ch === '}') { braceDepth -= 1; current += ch; continue; }
    if (ch === '[') { bracketDepth += 1; current += ch; continue; }
    if (ch === ']') { bracketDepth -= 1; current += ch; continue; }
    if (ch === ',' && braceDepth === 0 && bracketDepth === 0) {
      items.push(current.trim());
      current = '';
      continue;
    }
    current += ch;
  }
  if (quoteChar || braceDepth !== 0 || bracketDepth !== 0) return null;
  if (current.trim()) items.push(current.trim());
  return items;
}

function parseFlowList(raw) {
  const inner = unwrapDelimited(raw, '[', ']');
  if (inner === null) return null;
  if (!inner.trim()) return [];
  return splitTopLevelCommas(inner);
}

function parseRepoName(raw) {
  const repo = parseYamlScalar(raw).toLowerCase();
  return REPO_RE.test(repo) ? repo : '';
}

function parseSkipRepoItem(raw) {
  const inner = unwrapDelimited(raw, '{', '}');
  if (inner !== null) {
    const parts = splitTopLevelCommas(inner);
    if (!parts) return '';
    for (const part of parts) {
      const kv = part.match(/^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$/);
      if (kv && kv[1] === 'repo') return parseRepoName(kv[2]);
    }
    return '';
  }
  return parseRepoName(raw);
}

const isBlockScalar = (raw) => /^[|>][+-]?\d*(?:\s+#.*)?$/.test(String(raw || '').trim());

function parseDeliveryManifest(yamlText) {
  const entries = [];
  let manifestVersion = '';
  let section = '';
  let entryIndent = -1;
  let current = null;
  let listField = '';
  let listIndent = -1;
  let skipItemNeedsRepo = false;
  let blockScalarIndent = -1;

  const flush = () => {
    if (!current) return;
    const item = current;
    if (skipItemNeedsRepo) item.invalid = true;
    current = null;
    listField = '';
    listIndent = -1;
    skipItemNeedsRepo = false;
    if (!COPY_SYNCED_SECTIONS.has(item.section)) return;
    const rawSource = String(item.source || '');
    const rawTarget = String(item.target || rawSource);
    const hasTrailingSlash = rawSource.endsWith('/') || rawTarget.endsWith('/');
    if (item.isDirectory === false && hasTrailingSlash) item.invalid = true;
    const isDirectory = item.isDirectory === true || hasTrailingSlash;
    const source = isDirectory ? rawSource.replace(/\/+$/, '') : rawSource;
    const target = isDirectory ? rawTarget.replace(/\/+$/, '') : rawTarget;
    if (item.delivery && item.delivery !== 'copy') item.invalid = true;
    if (item.syncMode && !ALLOWED_SYNC_MODES.has(item.syncMode)) item.invalid = true;
    const sourceTree = item.sourceTree || (ROOT_SOURCE_SECTIONS.has(item.section) ? 'root' : 'template');
    if (!ALLOWED_SOURCE_TREES.has(sourceTree)) item.invalid = true;
    if (item.includeRepos !== null && item.includeRepos.size === 0) item.invalid = true;
    if (item.invalid) {
      if (isSafeRelativePath(target)) {
        entries.push({
          section: item.section,
          source,
          target,
          sourceTree,
          isDirectory,
          includeRepos: item.includeRepos,
          skipRepos: item.skipRepos,
          invalid: true,
        });
      }
      return;
    }
    if (!isSafeRelativePath(source) || !isSafeRelativePath(target)) return;
    entries.push({
      section: item.section,
      source,
      target,
      sourceTree,
      isDirectory,
      includeRepos: item.includeRepos,
      skipRepos: item.skipRepos,
    });
  };

  const applyField = (key, rawValue, fieldIndent) => {
    if (isBlockScalar(rawValue)) { blockScalarIndent = fieldIndent; return; }
    if (key === 'source') { current.source = parseYamlScalar(rawValue); return; }
    if (key === 'target') { current.target = parseYamlScalar(rawValue); return; }
    if (key === 'source_tree') { current.sourceTree = parseYamlScalar(rawValue); return; }
    if (key === 'delivery') { current.delivery = parseYamlScalar(rawValue); return; }
    if (key === 'sync_mode') { current.syncMode = parseYamlScalar(rawValue); return; }
    if (key === 'is_directory') {
      const val = parseYamlScalar(rawValue).toLowerCase();
      if (val === 'true') current.isDirectory = true;
      else if (val === 'false') current.isDirectory = false;
      else current.invalid = true;
      return;
    }
    if (key === 'include_repos') {
      current.includeRepos = new Set();
      const flow = parseFlowList(rawValue);
      if (flow !== null) {
        for (const item of flow) {
          const repo = parseRepoName(item);
          if (repo) current.includeRepos.add(repo);
          else current.invalid = true;
        }
      } else if (!parseYamlScalar(rawValue)) {
        listField = 'include_repos';
        listIndent = fieldIndent;
      } else {
        current.invalid = true;
      }
      return;
    }
    if (key === 'skip_repos') {
      const flow = parseFlowList(rawValue);
      if (flow !== null) {
        for (const item of flow) {
          const repo = parseSkipRepoItem(item);
          if (repo) current.skipRepos.add(repo);
          else current.invalid = true;
        }
      } else if (!parseYamlScalar(rawValue)) {
        listField = 'skip_repos';
        listIndent = fieldIndent;
      } else {
        current.invalid = true;
      }
    }
  };

  for (const line of String(yamlText || '').replace(/\r\n/g, '\n').split('\n')) {
    if (/^\s*(?:#.*)?$/.test(line)) continue;
    const indent = line.match(/^ */)[0].length;
    const trimmed = line.slice(indent);
    if (blockScalarIndent >= 0) {
      if (indent > blockScalarIndent) continue;
      blockScalarIndent = -1;
    }
    if (indent === 0) {
      const sectionMatch = trimmed.match(/^([A-Za-z][A-Za-z0-9_]*):(?:\s*(.*))?$/);
      if (sectionMatch) {
        flush();
        section = sectionMatch[1];
        entryIndent = -1;
        if (section === 'version') manifestVersion = parseYamlScalar(sectionMatch[2]);
        if (isBlockScalar(sectionMatch[2])) blockScalarIndent = 0;
      }
      continue;
    }
    if (!COPY_SYNCED_SECTIONS.has(section)) continue;
    if (listField && (indent < listIndent || (indent === listIndent && !trimmed.startsWith('- ') && trimmed !== '-'))) {
      if (skipItemNeedsRepo && current) current.invalid = true;
      skipItemNeedsRepo = false;
      listField = '';
      listIndent = -1;
    }
    if (listField && current) {
      if (trimmed.startsWith('- ') || trimmed === '-') {
        if (skipItemNeedsRepo) {
          current.invalid = true;
          skipItemNeedsRepo = false;
        }
        const afterDash = trimmed.slice(1).trim();
        if (listField === 'include_repos') {
          const repo = parseRepoName(afterDash);
          if (repo) current.includeRepos.add(repo);
          else current.invalid = true;
        } else if (!afterDash) {
          skipItemNeedsRepo = true;
        } else if (afterDash.startsWith('{')) {
          const repo = parseSkipRepoItem(afterDash);
          if (repo) current.skipRepos.add(repo);
          else current.invalid = true;
        } else {
          const kv = afterDash.match(/^([A-Za-z_][A-Za-z0-9_]*):(?:\s*(.*))?$/);
          if (kv) {
            if (isBlockScalar(kv[2])) blockScalarIndent = indent + trimmed.indexOf(afterDash);
            if (kv[1] === 'repo') {
              const repo = parseRepoName(kv[2]);
              if (repo) current.skipRepos.add(repo);
              else current.invalid = true;
            } else {
              skipItemNeedsRepo = true;
            }
          } else {
            const repo = parseRepoName(afterDash);
            if (repo) current.skipRepos.add(repo);
            else current.invalid = true;
          }
        }
      } else if (listField === 'skip_repos') {
        const kv = trimmed.match(/^([A-Za-z_][A-Za-z0-9_]*):(?:\s*(.*))?$/);
        if (kv) {
          if (isBlockScalar(kv[2])) blockScalarIndent = indent;
          else if (kv[1] === 'repo') {
            const repo = parseRepoName(kv[2]);
            if (repo) current.skipRepos.add(repo);
            else current.invalid = true;
            skipItemNeedsRepo = false;
          }
        }
      } else if (listField === 'include_repos') {
        current.invalid = true;
      }
      continue;
    }
    if ((trimmed.startsWith('- ') || trimmed === '-') && (entryIndent < 0 || indent <= entryIndent)) {
      flush();
      entryIndent = indent;
      current = {
        section, source: '', target: '', sourceTree: '', isDirectory: null,
        delivery: '', syncMode: '', includeRepos: null, skipRepos: new Set(),
        propIndent: -1, invalid: false,
      };
      if (trimmed.startsWith('- ')) {
        const rest = trimmed.slice(2);
        const leadingSpaces = rest.match(/^ */)[0].length;
        const propText = rest.slice(leadingSpaces);
        if (propText && !propText.startsWith('#')) {
          current.propIndent = indent + 2 + leadingSpaces;
          const kv = propText.match(/^([A-Za-z_][A-Za-z0-9_]*):(?:\s*(.*))?$/);
          if (kv) applyField(kv[1], kv[2] ?? '', current.propIndent);
          else current.invalid = true;
        }
      }
      continue;
    }
    if (current && indent > entryIndent) {
      if (current.propIndent < 0) current.propIndent = indent;
      if (indent === current.propIndent) {
        const kv = trimmed.match(/^([A-Za-z_][A-Za-z0-9_]*):(?:\s*(.*))?$/);
        if (kv) applyField(kv[1], kv[2] ?? '', indent);
      }
    }
  }
  flush();
  if (manifestVersion !== '1') return [];
  return entries;
}

function isEligibleForReceiver(entry, receiver) {
  const repo = String(receiver || '').trim().toLowerCase();
  if (!repo) return false;
  if (entry.includeRepos !== null && !entry.includeRepos.has(repo)) return false;
  if (entry.skipRepos.has(repo)) return false;
  return true;
}

function resolveDeliveredSource(targetPath, receiver, manifest) {
  const cleanPath = String(targetPath || '').trim();
  if (!isSafeRelativePath(cleanPath)) return null;
  const exactMatches = manifest.filter((entry) => !entry.isDirectory && entry.target === cleanPath);
  if (exactMatches.length > 0) {
    if (exactMatches.length !== 1) return null;
    const matched = exactMatches[0];
    if (matched.invalid || !isEligibleForReceiver(matched, receiver)) return null;
    return {
      entry: matched,
      sourcePath: matched.sourceTree === 'template'
        ? `templates/consumer-repo/${matched.source}`
        : matched.source,
    };
  }
  let bestPrefixLen = -1;
  let bestMatches = [];
  for (const entry of manifest) {
    if (!entry.isDirectory || !cleanPath.startsWith(`${entry.target}/`)) continue;
    if (entry.target.length > bestPrefixLen) {
      bestPrefixLen = entry.target.length;
      bestMatches = [entry];
    } else if (entry.target.length === bestPrefixLen) {
      bestMatches.push(entry);
    }
  }
  if (bestMatches.length !== 1) return null;
  const matched = bestMatches[0];
  if (matched.invalid || !isEligibleForReceiver(matched, receiver)) return null;
  const relativePath = cleanPath.slice(matched.target.length + 1);
  if (!isSafeRelativePath(relativePath)) return null;
  const resolvedSource = `${matched.source}/${relativePath}`;
  return {
    entry: matched,
    sourcePath: matched.sourceTree === 'template'
      ? `templates/consumer-repo/${resolvedSource}`
      : resolvedSource,
  };
}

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

  // Tree + delivery manifest of one Workflows commit. Only main and its ancestors count as the source.
  const sourceState = async (ref) => {
    if (trees.has(ref)) return trees.get(ref);
    const { data: span } = await withRetry((client) => client.rest.repos.compareCommitsWithBasehead({
      owner, repo, basehead: `${ref}...main`, per_page: 1 }));
    let state = null;
    if (['ahead', 'identical'].includes(span.status) && !(Number(span.behind_by) > 0)) {
      const { data } = await withRetry((client) => client.rest.git.getTree({ owner, repo, tree_sha: ref, recursive: 'true' }));
      if (data.truncated === false) {
        const files = new Map();
        for (const file of data.tree) {
          if (file.type === 'blob' && file.mode !== '120000') files.set(file.path, file.sha);
        }
        const manifestSha = files.get(MANIFEST_PATH);
        if (manifestSha) {
          const { data: blob } = await withRetry((client) => client.rest.git.getBlob({
            owner, repo, file_sha: manifestSha }));
          const text = blob?.encoding === 'base64' && typeof blob.content === 'string'
            ? Buffer.from(blob.content, 'base64').toString('utf8')
            : (blob?.encoding === 'utf-8' && typeof blob.content === 'string' ? blob.content : '');
          const manifest = parseDeliveryManifest(text);
          if (manifest.length > 0) state = { files, manifest };
        }
      }
    }
    trees.set(ref, state);
    return state;
  };

  const recheckThread = async (item) => {
    const [itemOwner, itemRepo] = item.repository.split('/');
    const { repository, node } = await withRetry((client) => client.graphql(
      `query($owner:String!,$repo:String!,$pr:Int!,$thread:ID!){
        repository(owner:$owner,name:$repo){isPrivate pullRequest(number:$pr){state headRefOid headRefName isCrossRepository body}}
        node(id:$thread){... on PullRequestReviewThread{isResolved isOutdated path ${COMMENTS}}}
      }`,
      { owner: itemOwner, repo: itemRepo, pr: item.pr, thread: item.thread }));
    const pr = repository?.pullRequest;
    if (repository?.isPrivate !== false || !pr || pr.state !== 'OPEN' || pr.isCrossRepository !== false
      || String(pr.headRefOid || '').toLowerCase() !== item.head || pr.headRefName !== item.branch
      || deliverySource(pr.body) !== item.ref) {
      return 'pull request changed meanwhile';
    }
    if (!node || node.isResolved !== false || node.isOutdated !== false || node.path !== item.path) {
      return 'thread changed meanwhile';
    }
    if (!onlyReviewer(node.comments)) return 'answered meanwhile';
    return '';
  };

  const found = [];
  for (const receiver of receivers) {
    const [receiverOwner, receiverRepo] = receiver.split('/');
    try {
      const data = await withRetry((client) => client.graphql(THREADS, { owner: receiverOwner, repo: receiverRepo }));
      for (const [index, headBranch] of HEADS.entries()) {
        for (const pr of data.repository[`head${index}`].nodes) {
          const active = pr.reviewThreads.nodes.filter((thread) => !thread.isResolved && !thread.isOutdated);
          report.active += active.length;
          if (!active.length) continue;
          if (data.repository.isPrivate !== false) { leave('private receiver', active.length); continue; }
          if (pr.isCrossRepository || !actors.has(String(pr.author?.login || '').toLowerCase())) {
            leave('not a trusted delivery', active.length); continue;
          }
          if (pr.reviewThreads.pageInfo.hasNextPage) { leave('too many threads to read', active.length); continue; }
          const head = String(pr.headRefOid || '').toLowerCase();
          if (!SHA.test(head)) { leave('pull request head not confirmed', active.length); continue; }
          const ref = deliverySource(pr.body);
          const sourceInfo = ref && await sourceState(ref);
          if (!sourceInfo) { leave('source commit not confirmed', active.length); continue; }
          for (const thread of active) {
            const comments = thread.comments.nodes;
            if (!onlyReviewer(thread.comments)) {
              leave('a person takes part'); continue;
            }
            const resolved = resolveDeliveredSource(thread.path, receiver, sourceInfo.manifest);
            const expectedSha = resolved && sourceInfo.files.get(resolved.sourcePath);
            if (!expectedSha) { leave('file not delivered from source'); continue; }
            const { repository } = await withRetry((client) => client.graphql(
              'query($owner:String!,$repo:String!,$file:String!){repository(owner:$owner,name:$repo){object(expression:$file){... on Blob{oid}}}}',
              { owner: receiverOwner, repo: receiverRepo, file: `${head}:${thread.path}` }));
            if (repository?.object?.oid !== expectedSha) { leave('file differs from the source'); continue; }
            const twin = resolved.sourcePath.startsWith('templates/consumer-repo/')
              ? resolved.sourcePath.slice('templates/consumer-repo/'.length)
              : `templates/consumer-repo/${resolved.sourcePath}`;
            const sources = sourceInfo.files.get(twin) === expectedSha
              ? [resolved.sourcePath, twin]
              : [resolved.sourcePath];
            found.push({ repository: receiver, pr: pr.number, branch: headBranch, head, thread: thread.id,
              path: thread.path, sources, ref,
              body: comments[0].body, url: comments[0].url,
              replied: comments.some(ownReply) });
          }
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
          const beforeReply = await recheckThread(item);
          if (beforeReply) { leave(beforeReply); continue; }
          await withRetry((client) => client.graphql(
            'mutation($thread:ID!,$body:String!){addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:$thread,body:$body}){comment{id}}}',
            { thread: item.thread, body: `${REPLY_MARKER}\nThis file is the same as in ${source}, so the finding is recorded there: ${source}#${issue.number}. It does not block this delivery unless somebody answers here.` }));
        }
        // Somebody may have answered or Maint 68 may have replaced the PR head since the first read.
        const changed = await recheckThread(item);
        if (changed) { leave(changed); continue; }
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

module.exports = {
  fileSourceFindings,
  deliverySource,
  issueBody,
  parseDeliveryManifest,
  pathMarker,
  quote,
  resolveDeliveredSource,
  REPLY_MARKER,
};
