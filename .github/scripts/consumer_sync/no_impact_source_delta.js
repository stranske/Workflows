'use strict';

const { createHash } = require('node:crypto');
const { isDeepStrictEqual } = require('node:util');

const digest = bytes => 'sha256:' + createHash('sha256').update(bytes).digest('hex');
const commit = value => typeof value === 'string' && /^[a-f0-9]{40}$/.test(value);
const path = value => typeof value === 'string'
  && /^[\w./-]+$/.test(value)
  && value.split('/').every(part => part !== '' && part !== '.' && part !== '..');
const sorted = rows => [...rows].sort();
const requireEvidence = (valid, reason) => { if (!valid) throw new Error(reason); };

function classifySourceDelta({ plan, full, scope, registry }) {
  requireEvidence(scope.mode === 'source-delta' && plan.removals.length === 0
    && scope.plan_id === plan.plan_id && scope.full_plan_id === full.plan_id
    && commit(scope.base_sha) && commit(scope.source_commit)
    && scope.base_sha !== scope.source_commit && plan.entries.length > 0
    && plan.entries.length <= 4, 'no_impact_unbounded_plan');
  requireEvidence(plan.entries.every(entry =>
    entry.delivery === 'copy' && entry.is_directory === false && !entry.prune
      && entry.sync_mode === null && path(entry.target) && path(entry.resolved_source)
      && /^sha256:[a-f0-9]{64}$/.test(entry.content_sha256)
      && Array.isArray(entry.include_repos) && Array.isArray(entry.skip_repos)
      && entry.skip_repos.length === 0 && Array.isArray(entry.requires)
      && full.entries.some(row => isDeepStrictEqual(row, entry))),
  'no_impact_unverified_copy');

  const directlyChanged = plan.entries.filter(entry =>
    scope.matched_changed_paths?.includes(entry.resolved_source));
  requireEvidence(directlyChanged.length === 1, 'no_impact_expected_single_changed_source');
  const [primary] = directlyChanged;
  const dependencies = plan.entries.filter(entry => entry !== primary);
  const targets = sorted(dependencies.map(entry => entry.target));
  requireEvidence(primary.include_repos.length === 1 && registry.includes(primary.include_repos[0])
    && isDeepStrictEqual(sorted(primary.requires), targets)
    && isDeepStrictEqual(sorted(scope.dependency_targets || []), targets)
    && dependencies.every(entry => entry.include_repos.length === 0 && !entry.requires.length),
  'no_impact_expected_single_receiver_and_declared_dependencies');

  return { receiver: primary.include_repos[0], primary, dependencies };
}

// Match Maint 68's ordinary files_differ comparison. Python read_text and
// splitlines normalize line endings, and only the leading header is ignored.
function comparableLines(bytes) {
  const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes);
  const lines = text.split(/\r\n|[\n\r\v\f\u001c-\u001e\u0085\u2028\u2029]/u);
  if (lines.at(-1) === '') lines.pop();
  const firstContent = lines.findIndex(line => !/^[\p{White_Space}\u001f]*(?:#|$)/u.test(line));
  return firstContent < 0 ? [] : lines.slice(firstContent);
}

async function observeSourceDelta({ plan, full, scope, registry, readHead, readBytes, allowInstalledReceiver = false }) {
  const { receiver, primary, dependencies } = classifySourceDelta({ plan, full, scope, registry });
  // The trusted artifact binds the digest. Read the same resolved source at
  // its immutable hash too, before using any blob as evidence.
  let primaryLines;
  for (const entry of [primary, ...dependencies]) {
    const source = await readBytes('stranske/Workflows', scope.source_commit, entry.resolved_source);
    requireEvidence(Buffer.isBuffer(source) && digest(source) === entry.content_sha256,
      'no_impact_source_blob_mismatch:' + entry.target);
    if (entry === primary) primaryLines = comparableLines(source);
  }
  const rows = [];
  const batch = async tasks => {
    const settled = await Promise.allSettled(tasks);
    const failed = settled.find(result => result.status === 'rejected');
    if (failed) throw failed.reason;
    return settled.map(result => result.value);
  };
  // Keep the full registry; proof that a dependency is a no-op on only the
  // canaries is insufficient for final campaign authorization.
  const observe = async repo => {
    const head = await readHead(repo);
    requireEvidence(commit(head), 'no_impact_missing_default_head:' + repo);
    for (const entry of dependencies) {
      const bytes = await readBytes(repo, head, entry.target);
      requireEvidence(Buffer.isBuffer(bytes) && digest(bytes) === entry.content_sha256,
        'no_impact_dependency_changed:' + repo + ':' + entry.target);
    }
    const changed = [];
    if (repo === receiver) {
      const current = await readBytes(repo, head, primary.target);
      requireEvidence(Buffer.isBuffer(current), 'no_impact_receiver_blob_missing:' + repo);
      if (!isDeepStrictEqual(comparableLines(current), primaryLines)) changed.push(primary.target);
      else requireEvidence(allowInstalledReceiver && digest(current) === primary.content_sha256,
        'no_impact_receiver_change_not_observed:' + repo);
    }
    return { repo, head, changed_paths: changed };
  };
  for (let index = 0; index < registry.length; index += 4) {
    rows.push(...await batch(registry.slice(index, index + 4).map(observe)));
  }
  for (let index = 0; index < rows.length; index += 4) {
    await batch(rows.slice(index, index + 4).map(async ({ repo, head }) =>
      requireEvidence(await readHead(repo) === head, 'no_impact_default_head_changed:' + repo)));
  }
  return { receiver, target: primary.target, target_source: primary.resolved_source,
    content_sha256: primary.content_sha256, rows };
}

module.exports = { classifySourceDelta, observeSourceDelta };
