'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const {
  SOURCE_TYPES,
  extractIssueNumberFromPull,
  extractIssueSourceFromPull,
  normalizeSourceType,
  parseDependencyRepairPromotionSource,
  parseWorkflowSourceBlock,
  hasNoAutomationWorkflowContext,
  resolvePrSourceContext,
  sourceTypeFromCheckedTemplate,
  sourceTypeFromLabels,
} = require('../source_context.js');

const {
  extractIssueSourceFromPull: templateExtractIssueSourceFromPull,
  resolvePrSourceContext: templateResolvePrSourceContext,
} = require('../../../templates/consumer-repo/.github/scripts/source_context.js');

const { release3769, release3787 } = require('./fixtures/source-context-release-pulls.json');
// Synthetic trusted origin; the captured production body/title/branch stay exact.
const releasePull = {
  ...release3769,
  user: { login: process.env.RELEASE_PLEASE_AUTHOR || 'github-actions[bot]' },
  head: { ...release3769.head, repo: { full_name: 'octo/workflows' } },
  base: { repo: { full_name: 'octo/workflows' } },
};

test('release #3769 fixture retains production merged-fix changelog surface', () => {
  assert.equal(release3769.number, 3769);
  assert.equal(release3769.title, 'chore(main): release 1.37.21');
  assert.equal(release3769.head.ref, 'release-please--branches--main');
  assert.equal(release3769.head.sha, '08b07c8b1bfbe254d6d59f384f83d087a91ba93b');
  assert.match(
    release3769.body,
    /Record the already-merged artifact-discovery fix #3768 in the changelog/,
  );
  assert.match(
    release3769.body,
    /retain artifact discovery for incidental status links \(\[#3768\]\(https:\/\/github\.com\/stranske\/Workflows\/issues\/3768\)\)/,
  );
  for (const extract of [extractIssueSourceFromPull, templateExtractIssueSourceFromPull]) {
    assert.equal(extract({ body: release3769.body, title: release3769.title }).issueNumber, null);
  }
});

test('release #3769 retains automation provenance instead of the already-merged fix', () => {
  for (const resolve of [resolvePrSourceContext, templateResolvePrSourceContext]) {
    const source = resolve(releasePull);
    assert.equal(source.issueNumber, null);
    assert.equal(source.requiresIssue, false);
    assert.equal(source.sourceType, SOURCE_TYPES.AUTOMATION_RUN);
  }
});

test('release #3787 fixture retains production historical-fixes provenance surface', () => {
  // Exact production PR #3787 surface. Merged resolver 52712f28 still treated the
  // plural changelog noun as closing intent for #3782; the shared repair must not.
  assert.equal(release3787.number, 3787);
  assert.equal(release3787.title, 'chore(main): release 1.37.26');
  assert.equal(release3787.head.ref, 'release-please--branches--main');
  assert.equal(release3787.head.sha, 'dccfd5b4fabaa9748b66380bf1a108e15c18f61a');
  assert.match(
    release3787.body,
    /\*\*verifier:\*\* preserve release provenance for historical fixes \(\[#3782\]\(https:\/\/github\.com\/stranske\/Workflows\/issues\/3782\)\) \(\[52712f2\]\(https:\/\/github\.com\/stranske\/Workflows\/commit\/52712f28d058ba1b3d6f1b7ad27e7cdb40f48e28\)\)/,
  );
  for (const extract of [extractIssueSourceFromPull, templateExtractIssueSourceFromPull]) {
    assert.equal(extract({ body: release3787.body, title: release3787.title }).issueNumber, null);
  }
});

test('release #3787 historical plural fixes retain automation provenance', () => {
  const pull = {
    ...releasePull,
    ...release3787,
    head: { ...releasePull.head, ...release3787.head },
  };
  for (const resolve of [resolvePrSourceContext, templateResolvePrSourceContext]) {
    const source = resolve(pull);
    assert.equal(source.issueNumber, null);
    assert.equal(source.requiresIssue, false);
    assert.equal(source.sourceType, SOURCE_TYPES.AUTOMATION_RUN);
  }
});

test('release #3787 history preserves genuine Fix/Closes sources over declared local requests', () => {
  const pull = {
    ...releasePull,
    ...release3787,
    head: { ...releasePull.head, ...release3787.head },
  };
  for (const resolve of [resolvePrSourceContext, templateResolvePrSourceContext]) {
    for (const directive of ['Fix #123', 'Closes #123']) {
      for (const placement of ['body', 'title']) {
        const source = resolve({
          ...pull,
          body: pull.body + '\n<!-- workflow-source:local_request -->' +
            (placement === 'body' ? '\n' + directive : ''),
          title: placement === 'title' ? pull.title + ': ' + directive : pull.title,
        });
        assert.equal(source.sourceType, SOURCE_TYPES.GITHUB_ISSUE, `${placement}: ${directive}`);
        assert.equal(source.issueNumber, 123, `${placement}: ${directive}`);
        assert.equal(source.requiresIssue, true, `${placement}: ${directive}`);
      }
    }
  }
});

test('release branch automation inference requires the configured author and trusted head repository', () => {
  const previousAuthor = process.env.RELEASE_PLEASE_AUTHOR;
  process.env.RELEASE_PLEASE_AUTHOR = 'release-service[bot]';
  try {
    const trusted = { ...releasePull, user: { login: 'release-service[bot]' } };
    for (const resolve of [resolvePrSourceContext, templateResolvePrSourceContext]) {
      assert.equal(resolve(trusted).sourceType, SOURCE_TYPES.AUTOMATION_RUN);
      for (const pull of [
        { ...trusted, user: { login: 'human' } },
        { ...trusted, user: { login: 'github-actions[bot]' } },
        { ...trusted, user: {} },
        { ...trusted, head: { ...trusted.head, repo: { full_name: 'fork/workflows' } } },
        { ...trusted, head: { ref: trusted.head.ref } },
        { ...trusted, base: {} },
        release3769,
      ]) {
        const source = resolve(pull);
        assert.equal(source.sourceType, SOURCE_TYPES.UNKNOWN, JSON.stringify(pull));
        assert.equal(source.isValid, false);
      }
      const explicit = resolve({ ...trusted, user: { login: 'human' }, body: 'Closes #123' });
      assert.equal(explicit.issueNumber, 123);
      assert.equal(explicit.requiresIssue, true);
      const local = resolve({ ...trusted, user: { login: 'human' }, body: '<!-- workflow-source:local_request -->' });
      assert.equal(local.sourceType, SOURCE_TYPES.LOCAL_REQUEST);
    }
  } finally {
    if (previousAuthor === undefined) delete process.env.RELEASE_PLEASE_AUTHOR;
    else process.env.RELEASE_PLEASE_AUTHOR = previousAuthor;
  }
});

test('release history cannot hide genuine or ambiguous issue lineage', () => {
  for (const resolve of [resolvePrSourceContext, templateResolvePrSourceContext]) {
    for (const relation of [
      '<!-- meta:issue:123 -->', 'Closes #123', 'Related to #123',
      '<!-- meta:related-issue:123 -->', 'Fix issue #123',
      'The prior change was merged.\nFix #123',
    ]) {
      const source = resolve({ ...release3769, body: release3769.body + '\n' + relation });
      assert.equal(source.issueNumber, 123, relation);
      assert.equal(source.requiresIssue, true, relation);
    }
    const branchSource = resolve({ ...release3769, head: { ref: 'codex/issue-123-release' } });
    assert.equal(branchSource.issueNumber, 123);
    assert.equal(branchSource.requiresIssue, true);
    const ambiguous = resolve({ ...release3769, body: release3769.body + '\nRelated to #123\nRelated to #456' });
    assert.equal(ambiguous.issueNumber, null);
    const local = resolve({ ...release3769, body: release3769.body + '\n<!-- workflow-source:local_request -->\nRelated to #123' });
    assert.equal(local.sourceType, SOURCE_TYPES.LOCAL_REQUEST);
    assert.equal(local.requiresIssue, false);
  }
});

test('historical fix nouns are not closing directives, including formatted release tasks', () => {
  for (const extract of [extractIssueSourceFromPull, templateExtractIssueSourceFromPull]) {
    for (const body of [
      'Record the already-merged artifact-discovery fix #3768 in the changelog.',
      '- [x] Document the **previous fix** #3768.',
      'Include the merged fix #3768 in release history.',
      'preserve release provenance for historical fixes ([#3782](https://github.com/stranske/Workflows/issues/3782))',
      'Record the already-merged fixes #3782 in the changelog.',
      '- [x] Document the **historical fixes** #3782.',
    ]) {
      assert.equal(extract({ body }).issueNumber, null, body);
    }
    assert.equal(extract({ body: 'Fix #123' }).issueNumber, 123);
    assert.equal(extract({ body: 'The prior change was merged. Fix #123' }).issueNumber, 123);
  }
});

test('ambiguous explicit release issue references remain unresolved instead of inferring automation', () => {
  for (const resolve of [resolvePrSourceContext, templateResolvePrSourceContext]) {
    for (const body of [
      'Related to #123\nRelated to #456',
      'Closes #123\nFixes #456',
      '<!-- meta:issue:123 -->\n<!-- meta:issue:456 -->',
      '<!-- meta:related-issue:123 -->\n<!-- meta:related-issue:456 -->',
    ]) {
      const source = resolve({ ...releasePull, body: release3769.body + '\n' + body });
      assert.equal(source.issueNumber, null, body);
      assert.equal(source.sourceType, SOURCE_TYPES.UNKNOWN, body);
      assert.equal(source.isValid, false, body);
      assert.equal(source.requiresIssue, true, body);
      assert.equal(source.hasAmbiguousIssueSource, true, body);
    }
    for (const title of ['Fixes #123 and closes #456', 'Related to #123 and Related to #456']) {
      const source = resolve({ ...releasePull, title });
      assert.equal(source.sourceType, SOURCE_TYPES.UNKNOWN, title);
      assert.equal(source.requiresIssue, true, title);
    }
    const declared = resolve({
      ...releasePull,
      body: '<!-- workflow-source:automation_run -->\nCloses #123\nFixes #456',
    });
    assert.equal(declared.sourceType, SOURCE_TYPES.UNKNOWN);
    assert.equal(declared.requiresIssue, true);
  }
});

test('a historical fix noun cannot hide a subsequent closing directive on the same line', () => {
  for (const extract of [extractIssueSourceFromPull, templateExtractIssueSourceFromPull]) {
    for (const body of [
      'Revert the previous fix and Fix #123',
      'Revert the already-merged fix then **Fix** #123',
      'Revert the prior fix but fix issue #123',
      'Revert the previous fix #456 and Fix #123',
      'Revert the historical fixes #456 and Fixes #123',
      'Record historical fixes, then Fix issue #123',
    ]) {
      assert.deepEqual(extract({ body }), { issueNumber: 123, via: 'closing' }, body);
      assert.deepEqual(extract({ title: body }), { issueNumber: 123, via: 'closing' }, body);
      for (const resolve of [resolvePrSourceContext, templateResolvePrSourceContext]) {
        const source = resolve({ ...release3769, body });
        assert.equal(source.sourceType, SOURCE_TYPES.GITHUB_ISSUE, body);
        assert.equal(source.issueNumber, 123, body);
        assert.equal(source.requiresIssue, true, body);
      }
    }
  }
});

test('normalizeSourceType maps human aliases to canonical origin types', () => {
  assert.equal(normalizeSourceType('GitHub Issue'), SOURCE_TYPES.GITHUB_ISSUE);
  assert.equal(normalizeSourceType('local Codex request'), SOURCE_TYPES.LOCAL_REQUEST);
  assert.equal(normalizeSourceType('workflow run'), SOURCE_TYPES.AUTOMATION_RUN);
  assert.equal(normalizeSourceType('maintenance sync'), SOURCE_TYPES.SYNC_CAMPAIGN);
  assert.equal(normalizeSourceType('dependency update'), SOURCE_TYPES.DEPENDABOT);
  assert.equal(normalizeSourceType('review follow-up'), SOURCE_TYPES.REVIEW_FOLLOWUP);
  assert.equal(normalizeSourceType('direct PR'), SOURCE_TYPES.MANUAL_REMOTE);
  assert.equal(normalizeSourceType(''), SOURCE_TYPES.UNKNOWN);
});

test('extractIssueNumberFromPull keeps existing issue resolution behavior', () => {
  assert.equal(
    extractIssueNumberFromPull({
      body: '<!-- meta:issue:42 --> Run #2615 timed out',
      head: { ref: 'feature' },
      title: 'stuff',
    }),
    42,
  );
  assert.equal(
    extractIssueNumberFromPull({
      body: 'Run #2615 timed out. Relates to #88',
      head: { ref: 'feature' },
      title: 'stuff',
    }),
    88,
  );
  assert.equal(
    extractIssueNumberFromPull({
      body: 'Run #2615 timed out after 45 minutes',
      head: { ref: 'feature' },
      title: 'stuff',
    }),
    null,
  );
  assert.equal(
    extractIssueNumberFromPull({
      body: 'Review follow-up from PR #956',
      head: { ref: 'feature' },
      title: 'stuff',
    }),
    null,
  );
  assert.equal(
    extractIssueNumberFromPull({
      body: 'Mentioned #77 without an issue keyword',
      head: { ref: 'feature' },
      title: 'stuff',
    }),
    null,
  );
});

test('extractIssueNumberFromPull prefers an explicit body link over inferred branch and title issues', () => {
  assert.equal(
    extractIssueNumberFromPull({
      body: 'Related to #222',
      head: { ref: 'codex/issue-111-stale-branch' },
      title: 'Discuss issue #333',
    }),
    222,
  );
});

test('extractIssueNumberFromPull prefers one closing link over secondary body references', () => {
  assert.equal(
    extractIssueNumberFromPull({
      body: 'Related to #111 for context.\nCloses #222',
      head: { ref: 'codex/issue-222-fix' },
      title: 'Resolve issue #222',
    }),
    222,
  );
});

test('extractIssueNumberFromPull rejects ambiguous non-closing body references', () => {
  assert.equal(
    extractIssueNumberFromPull({
      body: 'Related to #111.\nReferences issue #222.',
      head: { ref: 'codex/issue-333-fallback' },
      title: 'Discuss issue #333',
    }),
    null,
  );
});

test('extractIssueNumberFromPull rejects distinct meta issue markers', () => {
  assert.equal(
    extractIssueNumberFromPull({
      body: '<!-- meta:issue:111 -->\n<!-- meta:issue:222 -->',
      head: { ref: 'codex/issue-111-fallback' },
      title: 'Resolve issue #111',
    }),
    null,
  );
  assert.equal(
    extractIssueNumberFromPull({
      body: '<!-- meta:issue:111 -->\n<!-- meta:issue:111 -->',
    }),
    111,
  );
});

test('extractIssueNumberFromPull ignores PR references in workflow source templates', () => {
  const context = resolvePrSourceContext({
    body: `
## Workflow Source

Started from:
- [ ] GitHub issue: #
- [x] Review follow-up from PR #315
- [ ] Direct PR / remote GitHub work
`,
    head: { ref: 'review-followup/source-context' },
    title: 'fix: address review follow-up',
  });

  assert.equal(extractIssueNumberFromPull({ body: 'Review follow-up from PR #315' }), null);
  assert.equal(context.sourceType, SOURCE_TYPES.REVIEW_FOLLOWUP);
  assert.equal(context.issueNumber, null);
  assert.equal(context.requiresIssue, false);
});

test('extractIssueNumberFromPull ignores arbitrary PR number references', () => {
  for (const body of [
    'Review follow-up from PR #123',
    'Follow-up from PR #123',
    'Original PR: #123',
    'Related to PR #123',
    'See pull request #123 for details',
    'Source PR #123 supplied the verifier evidence',
  ]) {
    assert.equal(extractIssueNumberFromPull({ body }), null, body);
  }
});

test('extractIssueNumberFromPull ignores bare issue-number mentions in PR descriptions', () => {
  assert.equal(extractIssueNumberFromPull({ body: '#123' }), null);
  assert.equal(extractIssueNumberFromPull({ body: 'see #123' }), null);
});

test('extractIssueNumberFromPull skips PR references before later issue references', () => {
  assert.equal(
    extractIssueNumberFromPull({
      body: 'Review follow-up from PR #315. Source issue #1937 tracks the fix.',
    }),
    1937,
  );
});

test('extractIssueNumberFromPull requires explicit issue wording for body references', () => {
  assert.equal(extractIssueNumberFromPull({ body: 'See PR #456 for context' }), null);
  assert.equal(extractIssueNumberFromPull({ body: 'Related to issue #456' }), 456);
  assert.equal(extractIssueNumberFromPull({ body: 'Closes #789' }), 789);
  assert.equal(extractIssueNumberFromPull({ body: 'Issue #123' }), 123);
  assert.equal(extractIssueNumberFromPull({ body: 'Linked issue #125' }), 125);
  assert.equal(extractIssueNumberFromPull({ body: 'Task #124 is ready' }), null);
  assert.equal(extractIssueNumberFromPull({ body: 'Resolve issue #123' }), 123);
  assert.equal(extractIssueNumberFromPull({ body: '> **Source:** Issue #123' }), 123);
  assert.equal(extractIssueNumberFromPull({ body: 'Known issue #123 blocks this PR' }), null);
  assert.equal(extractIssueNumberFromPull({ body: 'No issue #123 is linked' }), null);
  assert.equal(extractIssueNumberFromPull({ body: 'No linked issue #123 is real' }), null);
});

test('extractIssueNumberFromPull requires explicit issue wording for title references', () => {
  assert.equal(extractIssueNumberFromPull({ title: 'fix: resolve #55' }), 55);
  assert.equal(extractIssueNumberFromPull({ title: 'bump dependency (#55)' }), null);
  assert.equal(extractIssueNumberFromPull({ title: 'sync from Counter_Risk #502' }), null);
});

test('resolvePrSourceContext does not classify bare and PR-only mentions as issue-sourced', () => {
  for (const body of ['#123', 'see #123', 'Review follow-up from PR #123']) {
    const context = resolvePrSourceContext({ body, head: { ref: 'feature/no-source' }, title: 'Update docs' });
    assert.equal(context.issueNumber, null, body);
    assert.equal(context.requiresIssue, false, body);
  }
});

test('resolvePrSourceContext still classifies explicit issue-sourced references', () => {
  const context = resolvePrSourceContext({ body: 'Closes #123', head: { ref: 'feature/fix' }, title: 'Fix bug' });
  assert.equal(context.issueNumber, 123);
  assert.equal(context.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
  assert.equal(context.requiresIssue, true);
});

test('parseWorkflowSourceBlock reads source-context fields from hidden block', () => {
  const block = parseWorkflowSourceBlock(`
<!-- workflow-source:start -->
origin: local_request
source_ref: codex-thread-abc
lifecycle: substantive_delivery
automation: verifier_required
<!-- workflow-source:end -->
`);

  assert.deepEqual(block, {
    origin: 'local_request',
    source_ref: 'codex-thread-abc',
    lifecycle: 'substantive_delivery',
    automation: 'verifier_required',
  });
});

test('dependency repair promotion marker supplies explicit dependency source context', () => {
  const marker = [
    '<!-- dependency-repair-promotion:v1 ',
    JSON.stringify({
      source_pr: 2795,
      source_base_sha: 'a'.repeat(40),
      source_head_sha: 'b'.repeat(40),
      promotion_base_sha: 'c'.repeat(40),
      ignored_untrusted_field: '__proto__',
    }),
    ' -->',
  ].join('');
  const context = resolvePrSourceContext({
    body: marker,
    head: { ref: 'agent/deps-repair-2795' },
    title: 'fix(deps): repair setup-python v7 compatibility',
    labels: [
      { name: 'dependency:repair-promotion' },
      { name: 'workflow:source-dependabot' },
    ],
  });

  assert.deepEqual(parseDependencyRepairPromotionSource(marker), {
    source_pr: 2795,
    source_base_sha: 'a'.repeat(40),
    source_head_sha: 'b'.repeat(40),
    promotion_base_sha: 'c'.repeat(40),
  });
  assert.equal(context.sourceType, SOURCE_TYPES.DEPENDABOT);
  assert.equal(context.sourceRef, 'dependency-pr:#2795');
  assert.equal(context.isExplicit, true);
  assert.equal(context.isValid, true);
  assert.equal(context.requiresIssue, false);
});

test('underscore dependency source label authorizes a valid promotion marker', () => {
  const marker = `<!-- dependency-repair-promotion:v1 ${JSON.stringify({
    source_pr: 2795,
    source_base_sha: 'a'.repeat(40),
    source_head_sha: 'b'.repeat(40),
    promotion_base_sha: 'c'.repeat(40),
  })} -->`;
  const context = resolvePrSourceContext({
    body: `${marker}\nFixes #99`,
    labels: [
      { name: 'dependency:repair-promotion' },
      { name: 'workflow_source_dependabot' },
    ],
  });

  assert.equal(context.sourceType, SOURCE_TYPES.DEPENDABOT);
  assert.equal(context.issueNumber, null);
});

test('dependency repair promotion marker suppresses incidental issue references', () => {
  const marker = [
    '<!-- dependency-repair-promotion:v1 ',
    JSON.stringify({
      source_pr: 2795,
      source_base_sha: 'a'.repeat(40),
      source_head_sha: 'b'.repeat(40),
      promotion_base_sha: 'c'.repeat(40),
    }),
    ' -->',
  ].join('');
  const context = resolvePrSourceContext({
    body: `${marker}\nFixes #99`,
    head: { ref: 'agent/deps-repair-2795' },
    labels: [
      { name: 'dependency:repair-promotion' },
      { name: 'workflow:source-dependabot' },
    ],
  });

  assert.equal(context.sourceType, SOURCE_TYPES.DEPENDABOT);
  assert.equal(context.issueNumber, null);
  assert.equal(context.sourceRef, 'dependency-pr:#2795');
  assert.equal(context.requiresIssue, false);
});

test('untrusted dependency repair promotion marker preserves issue routing', () => {
  const marker = [
    '<!-- dependency-repair-promotion:v1 ',
    JSON.stringify({
      source_pr: 2795,
      source_base_sha: 'a'.repeat(40),
      source_head_sha: 'b'.repeat(40),
      promotion_base_sha: 'c'.repeat(40),
    }),
    ' -->',
  ].join('');
  const context = resolvePrSourceContext({
    body: `${marker}\nFixes #99`,
    head: { ref: 'feature/forged-promotion-marker' },
  });

  assert.equal(context.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
  assert.equal(context.issueNumber, 99);
  assert.equal(context.sourceRef, '#99');
  assert.equal(context.requiresIssue, true);
});

test('malformed dependency repair promotion marker does not authorize source context', () => {
  const context = resolvePrSourceContext({
    body: '<!-- dependency-repair-promotion:v1 {"source_pr":2795} -->',
    head: { ref: 'agent/deps-repair-2795' },
    title: 'fix(deps): repair setup-python v7 compatibility',
  });

  assert.equal(context.sourceType, SOURCE_TYPES.UNKNOWN);
  assert.equal(context.isExplicit, false);
  assert.equal(context.isValid, false);
});

test('partial promotion label sets do not authorize suppression of issue routing', () => {
  const marker = [
    '<!-- dependency-repair-promotion:v1 ',
    JSON.stringify({
      source_pr: 2795,
      source_base_sha: 'a'.repeat(40),
      source_head_sha: 'b'.repeat(40),
      promotion_base_sha: 'c'.repeat(40),
    }),
    ' -->',
  ].join('');
  const partialLabelSets = [
    [{ name: 'dependency:repair-promotion' }],
    [{ name: 'workflow:source-dependabot' }],
    [{ name: 'dependency:repair-promotion' }, { name: 'workflow:source-sync' }],
  ];

  for (const labels of partialLabelSets) {
    const context = resolvePrSourceContext({
      body: `${marker}\nFixes #99`,
      head: { ref: 'agent/deps-repair-2795' },
      labels,
    });

    assert.equal(context.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
    assert.equal(context.issueNumber, 99);
    assert.equal(context.sourceRef, '#99');
    assert.equal(context.requiresIssue, true);
  }
});

test('mismatched promotion payloads preserve issue routing even when both labels are present', () => {
  const mismatchedPayloads = [
    {
      source_pr: 0,
      source_base_sha: 'a'.repeat(40),
      source_head_sha: 'b'.repeat(40),
      promotion_base_sha: 'c'.repeat(40),
    },
    {
      source_pr: 2795,
      source_base_sha: 'a'.repeat(40),
      source_head_sha: 'not-a-sha',
      promotion_base_sha: 'c'.repeat(40),
    },
    {
      source_pr: 2795,
      source_base_sha: 'a'.repeat(40),
      source_head_sha: 'b'.repeat(40),
    },
  ];

  for (const payload of mismatchedPayloads) {
    const marker = `<!-- dependency-repair-promotion:v1 ${JSON.stringify(payload)} -->`;
    assert.equal(parseDependencyRepairPromotionSource(marker), null);

    const context = resolvePrSourceContext({
      body: `${marker}\nFixes #99`,
      head: { ref: 'agent/deps-repair-2795' },
      labels: [
        { name: 'dependency:repair-promotion' },
        { name: 'workflow:source-dependabot' },
      ],
    });

    assert.equal(context.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
    assert.equal(context.issueNumber, 99);
    assert.equal(context.sourceRef, '#99');
    assert.equal(context.requiresIssue, true);

    const templateContext = templateResolvePrSourceContext({
      body: `${marker}\nFixes #99`,
      head: { ref: 'agent/deps-repair-2795' },
      labels: [
        { name: 'dependency:repair-promotion' },
        { name: 'workflow:source-dependabot' },
      ],
    });

    assert.equal(templateContext.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
    assert.equal(templateContext.issueNumber, 99);
    assert.equal(templateContext.sourceRef, '#99');
    assert.equal(templateContext.requiresIssue, true);
  }
});

test('consumer template resolver stays behaviorally synchronized on promotion trust', () => {
  const marker = [
    '<!-- dependency-repair-promotion:v1 ',
    JSON.stringify({
      source_pr: 2795,
      source_base_sha: 'a'.repeat(40),
      source_head_sha: 'b'.repeat(40),
      promotion_base_sha: 'c'.repeat(40),
    }),
    ' -->',
  ].join('');
  const labelSets = [
    [{ name: 'dependency:repair-promotion' }, { name: 'workflow:source-dependabot' }],
    [{ name: 'dependency:repair-promotion' }],
    [{ name: 'workflow:source-dependabot' }],
    [],
  ];

  for (const labels of labelSets) {
    const pull = {
      body: `${marker}\nFixes #99`,
      head: { ref: 'agent/deps-repair-2795' },
      labels,
    };

    assert.deepEqual(
      templateResolvePrSourceContext(pull),
      resolvePrSourceContext(pull),
    );
  }
});

test('promotion marker casing must match the dependency repair contract', () => {
  const context = resolvePrSourceContext({
    body: [
      '<!-- Dependency-Repair-Promotion:v1 ',
      JSON.stringify({
        schema: 'dependency-repair-promotion/v1',
        source_repo: 'stranske/Workflows',
        source_pr: 2795,
        source_head_sha: 'a'.repeat(40),
        promotion_base_sha: 'b'.repeat(40),
        classification: 'coupled-repair',
      }),
      ' -->',
    ].join(''),
  });

  assert.equal(context.sourceType, SOURCE_TYPES.UNKNOWN);
  assert.equal(context.isExplicit, false);
  assert.equal(context.isValid, false);
});

test('sourceTypeFromCheckedTemplate reads direct GitHub PR source choice', () => {
  const body = `
## Workflow Source

Started from:
- [ ] GitHub issue: #
- [x] Direct PR / remote GitHub work
- [ ] Local Codex/user request
`;

  assert.equal(sourceTypeFromCheckedTemplate(body), SOURCE_TYPES.MANUAL_REMOTE);
});

test('sourceTypeFromCheckedTemplate accepts slash-separated local request wording', () => {
  const body = `
## Workflow Source

Started from:
- [ ] GitHub issue: #
- [x] Local Codex/user request

Automation intent:
- [ ] Human-only unless checks fail
`;

  assert.equal(sourceTypeFromCheckedTemplate(body), SOURCE_TYPES.LOCAL_REQUEST);
});

test('sourceTypeFromCheckedTemplate preserves source choice without automation intent opt-out', () => {
  const body = `
## Workflow Source

Started from:
- [ ] GitHub issue: #
- [x] Local Codex/user request

Automation intent:
- [x] Human-only unless checks fail
`;

  assert.equal(sourceTypeFromCheckedTemplate(body), SOURCE_TYPES.LOCAL_REQUEST);
  const context = resolvePrSourceContext({ body });
  assert.equal(context.sourceType, SOURCE_TYPES.LOCAL_REQUEST);
  assert.equal(context.noAutomation, false);
});

test('automation intent checkboxes do not disable automation without started-from source', () => {
  const body = `
## Workflow Source

Automation intent:
- [x] Human-only unless checks fail
`;

  const context = resolvePrSourceContext({ body });
  assert.equal(sourceTypeFromCheckedTemplate(body), SOURCE_TYPES.UNKNOWN);
  assert.equal(context.sourceType, SOURCE_TYPES.UNKNOWN);
  assert.equal(context.noAutomation, false);
});

test('sourceTypeFromCheckedTemplate treats human-only PRs as manual remote work', () => {
  const body = `
## Workflow Source

Started from:
- [ ] GitHub issue: #
- [x] Do not automate

Automation intent:
- [x] Human-only unless checks fail
`;

  assert.equal(sourceTypeFromCheckedTemplate(body), SOURCE_TYPES.MANUAL_REMOTE);
});

test('resolvePrSourceContext marks no-automation sources without changing source type', () => {
  const context = resolvePrSourceContext({
    body: `
## Workflow Source

Started from:
- [x] Do not automate

Automation intent:
- [x] Human-only unless checks fail
`,
  });

  assert.equal(context.sourceType, SOURCE_TYPES.MANUAL_REMOTE);
  assert.equal(context.noAutomation, true);
  assert.equal(hasNoAutomationWorkflowContext({ labels: [{ name: 'workflow:no-automation' }] }), true);
  assert.equal(hasNoAutomationWorkflowContext({ body: '<!-- workflow-source:no_automation -->' }), true);
  assert.equal(hasNoAutomationWorkflowContext({
    body: `
<!-- workflow-source:start -->
origin: local_request
automation: no_automation
<!-- workflow-source:end -->
`,
  }), true);
});

test('resolvePrSourceContext normalizes explicit no-automation to a valid manual source', () => {
  const context = resolvePrSourceContext({
    body: `
<!-- workflow-source:start -->
automation: no_automation
<!-- workflow-source:end -->
`,
  });

  assert.equal(context.sourceType, SOURCE_TYPES.MANUAL_REMOTE);
  assert.equal(context.noAutomation, true);
  assert.equal(context.isExplicit, true);
  assert.equal(context.isValid, true);
  assert.equal(context.requiresIssue, false);
});

test('resolvePrSourceContext preserves legacy human-only no-automation wording', () => {
  const context = resolvePrSourceContext({
    body: `
## Workflow Source

Started from:
- [x] Human-only
`,
  });

  assert.equal(context.sourceType, SOURCE_TYPES.MANUAL_REMOTE);
  assert.equal(context.noAutomation, true);
});

test('sourceTypeFromCheckedTemplate rejects ambiguous checked source choices', () => {
  const body = `
## Workflow Source

Started from:
- [x] GitHub issue: #123
- [x] Direct PR / remote GitHub work
- [ ] Local Codex/user request
`;

  assert.equal(sourceTypeFromCheckedTemplate(body), SOURCE_TYPES.UNKNOWN);
});

test('sourceTypeFromLabels accepts workflow source labels', () => {
  const pull = {
    labels: [{ name: 'workflow:source-local-request' }],
  };

  assert.equal(sourceTypeFromLabels(pull), SOURCE_TYPES.LOCAL_REQUEST);
});

test('sourceTypeFromLabels rejects lookalike workflow source labels', () => {
  for (const label of [
    'workflow-source-sync',
    'workflow source sync',
    'workflow/source/maintenance',
  ]) {
    assert.equal(
      sourceTypeFromLabels({ labels: [{ name: label }] }),
      SOURCE_TYPES.UNKNOWN,
      label,
    );
  }
});

test('resolvePrSourceContext prefers source issue when issue metadata exists', () => {
  const context = resolvePrSourceContext({
    body: '<!-- meta:issue:123 -->\n<!-- workflow-source:local_request -->',
    head: { ref: 'codex/feature' },
    title: 'Implement change',
  });

  assert.equal(context.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
  assert.equal(context.issueNumber, 123);
  assert.equal(context.sourceRef, '#123');
  assert.equal(context.isValid, true);
  assert.equal(context.requiresIssue, true);
});

test('resolvePrSourceContext accepts explicit local request without issue', () => {
  const context = resolvePrSourceContext({
    body: '<!-- workflow-source:local_request -->\n<!-- workflow-source-ref:codex-thread-2026-04-26 -->',
    head: { ref: 'codex/source-context' },
    title: 'Add source context',
  });

  assert.equal(context.sourceType, SOURCE_TYPES.LOCAL_REQUEST);
  assert.equal(context.issueNumber, null);
  assert.equal(context.sourceRef, 'codex-thread-2026-04-26');
  assert.equal(context.isValid, true);
  assert.equal(context.requiresIssue, false);
});

test('resolvePrSourceContext infers sync and dependabot sources for maintenance PRs', () => {
  assert.equal(
    resolvePrSourceContext({
      body: '',
      head: { ref: 'sync/workflows-abcdef' },
      title: 'chore: sync template scripts',
    }).sourceType,
    SOURCE_TYPES.SYNC_CAMPAIGN,
  );

  assert.equal(
    resolvePrSourceContext({
      body: '',
      head: { ref: 'dependabot/pip/package-1.2.3' },
      title: 'deps: bump package',
      user: { login: 'dependabot[bot]' },
    }).sourceType,
    SOURCE_TYPES.DEPENDABOT,
  );
});

test('resolvePrSourceContext infers local_request for conventional work-branch prefixes', () => {
  const local = resolvePrSourceContext({
    body: '',
    head: { ref: 'feat/retire-plan-v3' },
    title: 'Change code',
  });

  assert.equal(local.sourceType, SOURCE_TYPES.LOCAL_REQUEST);
  assert.equal(local.isValid, true);
  assert.equal(local.requiresIssue, false);
  assert.equal(local.isExplicit, false);

  const automated = resolvePrSourceContext({
    body: '',
    head: { ref: 'chore/ledger-base-sync' },
    title: 'chore: sync ledger base',
    user: { login: 'github-actions[bot]' },
  });
  assert.equal(automated.sourceType, SOURCE_TYPES.AUTOMATION_RUN);
  assert.equal(automated.isValid, true);
  assert.equal(automated.requiresIssue, false);

  for (const branch of ['codex/no-issue-link', 'closer/foo']) {
    const lane = resolvePrSourceContext({ body: '', head: { ref: branch }, title: 'Change code' });
    assert.equal(lane.sourceType, SOURCE_TYPES.UNKNOWN);
    assert.equal(lane.isValid, false);
  }

  assert.deepEqual(
    templateResolvePrSourceContext({ body: '', head: { ref: 'feat/retire-plan-v3' }, title: 'Change code' }),
    local,
  );
});

test('bound generated sync provenance overrides incidental issue text', () => {
  const metadata = {
    schema: 'workflows-consumer-sync-pr/v1',
    consumer_repo: 'stranske/Fine-Art-Archive',
    source_repository: 'stranske/Workflows',
    source_sha: 'b'.repeat(40),
    plan_id: `sha256:${'a'.repeat(64)}`,
    source_commit: 'b'.repeat(40),
    sync_branch: 'sync/workflows-delivery',
  };
  const body = [
    '## Sync Summary',
    '',
    '- AGENTS.md (Incident: resolved: #3275)',
    '<!-- workflow-source:sync_campaign -->',
    `<!-- workflows-consumer-sync:v1 ${JSON.stringify(metadata)} -->`,
  ].join('\n');
  const pull = {
    body,
    head: {
      ref: 'sync/workflows-delivery',
      repo: { full_name: 'stranske/Fine-Art-Archive' },
    },
    base: { repo: { full_name: 'stranske/Fine-Art-Archive' } },
    title: 'chore: sync workflow templates',
    labels: [
      { name: 'sync' },
      { name: 'automated' },
      { name: 'workflow:source-sync' },
    ],
  };

  const context = resolvePrSourceContext(pull);
  assert.equal(context.sourceType, SOURCE_TYPES.SYNC_CAMPAIGN);
  assert.equal(context.issueNumber, null);
  assert.equal(context.sourceRef, `consumer-sync-plan:${metadata.plan_id}`);
  assert.equal(context.isExplicit, true);
  assert.equal(context.requiresIssue, false);
  assert.deepEqual(templateResolvePrSourceContext(pull), context);

  for (const controlledSourceLabel of [
    'workflow_source_sync',
    'workflow:source-maintenance',
    'workflow_source_maintenance',
  ]) {
    const aliasPull = {
      ...pull,
      labels: [
        { name: 'sync' },
        { name: 'automated' },
        { name: controlledSourceLabel },
      ],
    };
    const aliasContext = resolvePrSourceContext(aliasPull);
    assert.equal(aliasContext.sourceType, SOURCE_TYPES.SYNC_CAMPAIGN);
    assert.equal(aliasContext.issueNumber, null);
    assert.equal(aliasContext.sourceRef, `consumer-sync-plan:${metadata.plan_id}`);
    assert.equal(aliasContext.isExplicit, true);
    assert.equal(aliasContext.requiresIssue, false);
    assert.deepEqual(templateResolvePrSourceContext(aliasPull), aliasContext);
  }

  const unboundPulls = [
    {
      ...pull,
      labels: [{ name: 'sync' }, { name: 'automated' }],
    },
    {
      ...pull,
      labels: [{ name: 'sync' }, { name: 'workflow:source-sync' }],
    },
    ...[
      'workflow-source-sync',
      'workflow source sync',
      'workflow/source/maintenance',
    ].map((lookalikeLabel) => ({
      ...pull,
      labels: [
        { name: 'sync' },
        { name: 'automated' },
        { name: lookalikeLabel },
      ],
    })),
    {
      ...pull,
      head: { ...pull.head, ref: 'sync/workflows-candidate' },
    },
    {
      ...pull,
      head: { ...pull.head, repo: { full_name: 'stranske/Other-Repo' } },
    },
    {
      ...pull,
      head: { ref: pull.head.ref },
    },
    {
      ...pull,
      base: {},
    },
    {
      ...pull,
      body: body.replace(metadata.plan_id, 'sha256:not-an-immutable-plan'),
    },
    {
      ...pull,
      body: body.replace(metadata.source_sha, 'c'.repeat(40)),
    },
    {
      ...pull,
      body: body.replace(metadata.source_repository, 'example/Other-Workflows'),
    },
  ];
  for (const unboundPull of unboundPulls) {
    const unboundContext = resolvePrSourceContext(unboundPull);
    assert.equal(unboundContext.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
    assert.equal(unboundContext.issueNumber, 3275);
    assert.equal(unboundContext.requiresIssue, true);
  }
});

test('resolvePrSourceContext accepts explicit sync source markers from consumer sync PRs', () => {
  const context = resolvePrSourceContext({
    body: [
      '<!-- workflow-source:sync_campaign -->',
      '<!-- workflow-source-ref:stranske/Travel-Plan-Permission#956 -->',
      '## Sync Summary',
      '',
      '**Source:** stranske/Workflows',
      '**Template hash:** `863a67ed87f7`',
    ].join('\n'),
    head: { ref: 'sync/workflows-863a67ed87f7' },
    title: 'chore: sync workflow templates',
  });

  assert.equal(context.sourceType, SOURCE_TYPES.SYNC_CAMPAIGN);
  assert.equal(context.sourceRef, 'stranske/Travel-Plan-Permission#956');
  assert.equal(context.isValid, true);
  assert.equal(context.requiresIssue, false);
  assert.equal(context.isExplicit, true);
});

test('declared non-issue sources suppress coordination links but retain explicit closing overrides', () => {
  for (const resolve of [resolvePrSourceContext, templateResolvePrSourceContext]) {
    for (const declaration of [
      { body: '<!-- workflow-source:local_request -->', labels: [] },
      { body: '<!-- workflow-source:automation_run -->', labels: [] },
      { body: '', labels: [{ name: 'workflow:source-local-request' }] },
    ]) {
      const pull = { ...declaration, title: 'Repair source #1836',
        body: `${declaration.body}\nRelated to #1836`, head: { ref: 'codex/repair' } };
      const context = resolve(pull);
      assert.equal(context.requiresIssue, false, JSON.stringify(pull));
      assert.equal(context.issueNumber, null);
      for (const override of ['Closes #42', '<!-- meta:issue:42 -->']) {
        const overridden = resolve({ ...pull, body: `${pull.body}\n${override}` });
        assert.equal(overridden.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
        assert.equal(overridden.issueNumber, 42);
      }
    }
  }
});

test('resolvePrSourceContext accepts direct-pr labels without issue metadata', () => {
  const context = resolvePrSourceContext({
    body: '',
    head: { ref: 'maint/manual-doc-update' },
    title: 'docs: clarify workflow source handling',
    labels: [{ name: 'workflow:source-direct-pr' }],
  });

  assert.equal(context.sourceType, SOURCE_TYPES.MANUAL_REMOTE);
  assert.equal(context.issueNumber, null);
  assert.equal(context.isValid, true);
  assert.equal(context.requiresIssue, false);
});

test('resolvePrSourceContext does not treat review PR references as source issues', () => {
  const context = resolvePrSourceContext({
    body: [
      '## Workflow Source',
      '',
      'Started from:',
      '- [ ] GitHub issue: #',
      '- [x] Review follow-up from PR #956',
    ].join('\n'),
    head: { ref: 'review-followup/pr-956' },
    title: 'Address review feedback',
  });

  assert.equal(context.sourceType, SOURCE_TYPES.REVIEW_FOLLOWUP);
  assert.equal(context.issueNumber, null);
  assert.equal(context.isValid, true);
  assert.equal(context.requiresIssue, false);
});

test('resolvePrSourceContext leaves unrelated PRs unknown', () => {
  const context = resolvePrSourceContext({
    body: 'No source fields here',
    head: { ref: 'feature/no-source' },
    title: 'Change code',
  });

  assert.equal(context.sourceType, SOURCE_TYPES.UNKNOWN);
  assert.equal(context.isValid, false);
});

test('resolvePrSourceContext suppresses stale issue metadata on the bound corpus harvest job', () => {
  const pull = {
    body: [
      '<!-- meta:issue:2819 -->',
      'Closes #2819',
      '<!-- workflow-source:automation_run -->',
      '<!-- workflow-source-ref:maint-79-verifier-corpus-harvest -->',
    ].join('\n'),
    head: {
      ref: 'verifier-corpus-harvest/auto',
      repo: { full_name: 'stranske/Workflows' },
    },
    base: { repo: { full_name: 'stranske/Workflows' } },
    labels: [{ name: 'automation' }, { name: 'model-selection' }],
  };

  const context = resolvePrSourceContext(pull);
  assert.equal(context.sourceType, SOURCE_TYPES.AUTOMATION_RUN);
  assert.equal(context.issueNumber, null);
  assert.equal(context.sourceRef, 'workflow:maint-79-verifier-corpus-harvest');
  assert.equal(context.lifecycle, 'recurring_data_job');
  assert.equal(context.automation, 'corpus_harvest');
  assert.equal(context.requiresIssue, false);
  assert.equal(context.isRecurringDataJob, true);
  assert.deepEqual(templateResolvePrSourceContext(pull), context);
});

const repositoryRoot = path.resolve(process.env.WORKFLOWS_ROOT || path.join(__dirname, '../../..'));

function publisherFromWorkflow({ workflow, stepName, runId, branchSuffix = '' }) {
  const source = fs.readFileSync(path.join(repositoryRoot, workflow), 'utf8');
  const start = `      - name: ${stepName}\n`;
  const step = source.split(start)[1];
  assert.ok(step, `missing ${stepName} in ${workflow}`);
  const body = step.split('          body: |\n')[1];
  assert.ok(body, `missing create-pull-request body in ${workflow}`);
  const bodyEnd = body.split(/\n {6}- name: /)[0];
  const branch = step.match(/^          branch: (.+)$/m)?.[1];
  assert.ok(branch, `missing create-pull-request branch in ${workflow}`);
  const labels = step.match(/^          labels: ['\"]?(.+?)['\"]?$/m)?.[1]
    .split(',').map(label => label.trim()).filter(Boolean) || [];
  return {
    body: bodyEnd.replace(/^ {12}/gm, '')
      .replace(/\$\{\{ github\.server_url \}\}/g, 'https://github.com')
      .replace(/\$\{\{ github\.repository \}\}/g, 'stranske/Workflows')
      .replace(/\$\{\{ github\.run_id \}\}/g, runId),
    branch: branch.replace(/\$\{\{ github\.run_id \}\}/g, runId)
      .replace(/\$\{\{ inputs\['branch-suffix'\] && format\('-\{0\}', inputs\['branch-suffix'\]\) \|\| '' \}\}/, branchSuffix),
    labels: labels.map(name => ({ name })),
  };
}

test('resolvePrSourceContext recognizes the actual retained maintenance publisher bodies as automation runs', () => {
  const publishers = [
    {
      name: 'Maint 45 cosmetic repair',
      workflow: '.github/workflows/maint-45-cosmetic-repair.yml',
      stepName: 'Create cosmetic repair PR',
      runId: '45',
      sourceRef: 'maint-45-cosmetic-repair',
    },
    {
      name: 'Maint 84 stub pruning',
      workflow: '.github/workflows/maint-84-prune-agent-stubs.yml',
      stepName: 'Open or update the stub cleanup pull request',
      runId: '84',
      sourceRef: 'maint-84-prune-agent-stubs',
    },
    {
      name: 'Maint 86 model promotion preparation',
      workflow: '.github/workflows/maint-86-model-promotion-prepare.yml',
      stepName: 'Open promotion PR (human merges to approve)',
      runId: '86',
      sourceRef: 'maint-86-model-promotion-prepare',
    },
  ];

  for (const publisher of publishers) {
    const pull = publisherFromWorkflow(publisher);
    const context = resolvePrSourceContext({
      body: pull.body,
      head: { ref: pull.branch },
      labels: pull.labels,
    });
    assert.equal(context.sourceType, SOURCE_TYPES.AUTOMATION_RUN, publisher.name);
    assert.equal(context.sourceRef, publisher.sourceRef, publisher.name);
    assert.equal(context.issueNumber, null, publisher.name);
    assert.equal(context.isValid, true, publisher.name);
    assert.equal(context.requiresIssue, false, publisher.name);
  }
});

test('corpus harvest suppression requires the exact controlled repository branch and labels', () => {
  const basePull = {
    body: '<!-- meta:issue:2819 -->\nCloses #2819',
    head: {
      ref: 'verifier-corpus-harvest/auto',
      repo: { full_name: 'stranske/Workflows' },
    },
    base: { repo: { full_name: 'stranske/Workflows' } },
    labels: [{ name: 'automation' }, { name: 'model-selection' }],
  };
  const unboundPulls = [
    { ...basePull, labels: [{ name: 'automation' }] },
    { ...basePull, head: { ...basePull.head, ref: 'verifier-corpus-harvest/manual' } },
    { ...basePull, head: { ...basePull.head, repo: { full_name: 'stranske/Other' } } },
  ];
  for (const pull of unboundPulls) {
    const context = resolvePrSourceContext(pull);
    assert.equal(context.sourceType, SOURCE_TYPES.GITHUB_ISSUE);
    assert.equal(context.issueNumber, 2819);
    assert.equal(context.isRecurringDataJob, false);
  }
});

test('generated related-issue binding outranks synchronized incidental issue text', () => {
  for (const [name, extract, resolve] of [
    ['source', extractIssueSourceFromPull, resolvePrSourceContext],
    ['template', templateExtractIssueSourceFromPull, templateResolvePrSourceContext],
  ]) {
    for (const title of ['Issue #71', 'Related to #71', 'Repair metadata']) {
      for (const suffix of [
        'Fixes #72',
        'Issue #72',
        'Refs #72 and #73',
        'Fixes #72 and closes #73',
        '<!-- meta:related-issue:71 -->',
      ]) {
        const pull = {
          title,
          head: { ref: 'codex/issue-75-stale-branch' },
          body: [
            '<!-- pr-preamble:start -->',
            '<!-- meta:related-issue:71 -->',
            'Related to #71',
            '<!-- pr-preamble:end -->',
            '<!-- auto-status-summary:start -->',
            '## Scope',
            suffix,
            '<!-- auto-status-summary:end -->',
          ].join('\n'),
        };
        const message = `${name}: ${title} / ${suffix}`;
        assert.deepEqual(extract(pull), { issueNumber: 71, via: 'mention' }, message);
        const context = resolve(pull);
        assert.equal(context.issueNumber, 71, message);
        assert.equal(context.sourceType, SOURCE_TYPES.GITHUB_ISSUE, message);
        assert.equal(context.sourceRef, '#71', message);
        assert.equal(context.requiresIssue, true, message);

        // Incidental synchronized closing text must not override a declared
        // non-issue source by promoting this relation into closing intent.
        const localContext = resolve({
          ...pull,
          body: '<!-- workflow-source:local_request -->\n' + pull.body,
        });
        assert.equal(localContext.sourceType, SOURCE_TYPES.LOCAL_REQUEST, message);
        assert.equal(localContext.issueNumber, null, message);
        assert.equal(localContext.requiresIssue, false, message);
      }
    }
    const ambiguous = {
      title: 'Issue #71',
      head: { ref: 'codex/issue-71-fallback' },
      body: '<!-- meta:related-issue:71 -->\n<!-- meta:related-issue:72 -->\nFixes #73',
    };
    assert.deepEqual(extract(ambiguous), { issueNumber: null, via: null }, name);
    assert.equal(resolve(ambiguous).issueNumber, null, name);
    assert.deepEqual(extract({
      ...ambiguous, body: '<!-- meta:issue:74 -->\n' + ambiguous.body,
    }), { issueNumber: 74, via: 'meta' }, name);
    assert.deepEqual(extract({
      body: '<!-- meta:issue:74 -->\n<!-- meta:issue:75 -->\n<!-- meta:related-issue:71 -->',
    }), { issueNumber: null, via: null }, name);
    assert.deepEqual(extract({
      title: 'Fixes #74', body: '<!-- meta:related-issue:71 -->\nRelated to #72',
    }), { issueNumber: 74, via: 'closing' }, name);
    assert.deepEqual(extract({
      title: 'Fixes #74', body: '<!-- meta:related-issue:71 -->\nFixes #72',
    }), { issueNumber: null, via: null }, name);
  }
});

test('extractIssueSourceFromPull preserves provenance and ambiguity', () => {
  for (const [pull, expected] of [
    [{ body: '<!-- meta:issue:42 -->' }, { issueNumber: 42, via: 'meta' }],
    [{ body: 'Closes #42' }, { issueNumber: 42, via: 'closing' }],
    [{ body: 'Related to issue #42' }, { issueNumber: 42, via: 'mention' }],
    [{ body: '<!-- meta:related-issue:42 -->' }, { issueNumber: 42, via: 'mention' }],
    [{ head: { ref: 'codex/issue-42-example' } }, { issueNumber: 42, via: 'branch' }],
    [{ title: 'Issue #42' }, { issueNumber: 42, via: 'title' }],
    [{ body: 'Refs #42 and issue #43' }, { issueNumber: null, via: null }],
    [{ body: '<!-- meta:related-issue:42 --> Related to #43' }, { issueNumber: 42, via: 'mention' }],
    [{}, { issueNumber: null, via: null }],
  ]) {
    assert.deepEqual(extractIssueSourceFromPull(pull), expected);
    assert.equal(extractIssueNumberFromPull(pull), expected.issueNumber);
  }
});

test('explicit closing title intent is distinguished from incidental title relations', () => {
  for (const title of ['Fixes #42', 'Closes issue #42', 'Resolves #42']) {
    assert.deepEqual(extractIssueSourceFromPull({ title }), { issueNumber: 42, via: 'closing' });
    assert.deepEqual(extractIssueSourceFromPull({ title, body: '<!-- meta:related-issue:42 -->\nRelated to #42' }), { issueNumber: 42, via: 'closing' });
  }
  assert.deepEqual(extractIssueSourceFromPull({ title: 'Related to #42' }), { issueNumber: 42, via: 'title' });
  assert.deepEqual(extractIssueSourceFromPull({ title: 'Fixes #42 and resolves #43' }), { issueNumber: null, via: null });
  assert.deepEqual(extractIssueSourceFromPull({ title: 'Fixes #43', body: 'Related to #42' }), { issueNumber: 43, via: 'closing' });
});

test('explicit closing titles outrank incidental body mentions without selecting conflicting closing targets', () => {
  for (const resolve of [extractIssueSourceFromPull, require('../../../templates/consumer-repo/.github/scripts/source_context.js').extractIssueSourceFromPull]) {
    for (const body of ['Tests cover issue #456 behavior', 'Refs #456 and issue #789', '<!-- meta:related-issue:456 --> Related to #456']) {
      assert.deepEqual(resolve({ title: 'Fixes #123', body }), { issueNumber: 123, via: 'closing' });
    }
    assert.deepEqual(resolve({ title: 'Fixes #123', body: 'Closes #456' }), { issueNumber: null, via: null });
    assert.deepEqual(resolve({ title: 'Fixes #123 and closes #456', body: 'Closes #123' }), { issueNumber: null, via: null });
    assert.deepEqual(resolve({ title: 'Fixes #123', body: 'Closes #123' }), { issueNumber: 123, via: 'closing' });
    assert.deepEqual(resolve({ title: 'Fixes #123', body: '<!-- meta:issue:456 -->' }), { issueNumber: null, via: null });
    assert.deepEqual(resolve({ title: 'Related to #123', body: 'Refs #456' }), { issueNumber: 456, via: 'mention' });
  }
});

test('explicit closing title and metadata conflicts stay unresolved in both resolvers', () => {
  for (const implementation of [
    require('../source_context.js'),
    require('../../../templates/consumer-repo/.github/scripts/source_context.js'),
  ]) {
    for (const title of ['Fixes #123', 'Closes issue #123', 'Resolves #123', 'Fixes #456 and closes #123']) {
      for (const declaration of ['', '<!-- workflow-source:local_request -->\n']) {
        const pull = {
          title,
          body: declaration + '<!-- meta:issue:456 -->\nCloses #456',
          head: { ref: 'codex/issue-456-stale-binding' },
        };
        assert.deepEqual(implementation.extractIssueSourceFromPull(pull), { issueNumber: null, via: null });
        const context = implementation.resolvePrSourceContext(pull);
        assert.equal(context.issueNumber, null);
        assert.equal(context.sourceType, SOURCE_TYPES.UNKNOWN);
        assert.equal(context.hasAmbiguousIssueSource, true);
        assert.equal(context.requiresIssue, true);
        assert.equal(context.isValid, false);
      }
    }
    for (const title of ['Fixes #456', 'Fixes #456 and closes #456', 'Related to #123', 'Implement source repair']) {
      const pull = {
        title,
        // Synchronized source text can mention a different closing issue.
        body: '<!-- meta:issue:456 -->\nCloses #789',
      };
      assert.deepEqual(implementation.extractIssueSourceFromPull(pull), { issueNumber: 456, via: 'meta' });
      const context = implementation.resolvePrSourceContext(pull);
      assert.equal(context.issueNumber, 456);
      assert.equal(context.hasAmbiguousIssueSource, false);
      assert.equal(context.requiresIssue, true);
    }
  }
});


test('negated closing titles preserve metadata without masking a later affirmative target', () => {
  for (const implementation of [require('../source_context.js'), require('../../../templates/consumer-repo/.github/scripts/source_context.js')]) {
    for (const title of [
      'Does not fix #123', 'Do not close issue #123', "Doesn't resolve #123",
      'Never fixes #123', 'Avoid closing #123', 'Without fixing #123',
      'Does not actually fix #123', 'Does **not fix** #123',
      'Does not fix #123 but closes #456', 'Not only fixes #456 but also closes #456',
    ]) {
      const pull = { title, body: '<!-- meta:issue:456 -->' };
      assert.deepEqual(implementation.extractIssueSourceFromPull(pull), { issueNumber: 456, via: 'meta' }, title);
      const context = implementation.resolvePrSourceContext(pull);
      assert.equal(context.hasAmbiguousIssueSource, false, title);
      assert.equal(context.issueNumber, 456, title);
    }
    for (const title of ['Does not fix #789 but closes #123', 'Never fix #789; Fixes #123', 'Do not fix\nFixes #123']) {
      const context = implementation.resolvePrSourceContext({ title, body: '<!-- meta:issue:456 -->' });
      assert.equal(context.hasAmbiguousIssueSource, true, title);
      assert.equal(context.issueNumber, null, title);
    }
  }
});

test('closing keyword extraction does not bridge across newlines in changelog sections', () => {
  const changelog = [
    '### Bug Fixes',
    '',
    '* **#6533:** correct agent:retry docs and stop test writing repo root ([#6608](https://github.com/stranske/Workflows/issues/6608))',
  ].join('\n');
  for (const implementation of [
    require('../source_context.js'),
    require('../../../templates/consumer-repo/.github/scripts/source_context.js'),
  ]) {
    assert.deepEqual(
      [...implementation.extractClosingIssueNumbersFromText(changelog, { repository: 'stranske/Workflows' })],
      [],
    );
    assert.deepEqual(
      [...implementation.extractClosingIssueNumbersFromText('### Bug Fixes\n#6533')],
      [],
    );
    assert.deepEqual(
      [...implementation.extractClosingIssueNumbersFromText('### Bug Fixes\n\nFixes #6533')],
      [6533],
    );
    assert.deepEqual(
      [...implementation.extractClosingIssueNumbersFromText('**Fixes** #6533')],
      [6533],
    );
    assert.deepEqual(
      [...implementation.extractClosingIssueNumbersFromText('Closes stranske/Workflows#6533', { repository: 'stranske/Workflows' })],
      [6533],
    );
    assert.deepEqual(
      [...implementation.extractClosingIssueNumbersFromText('Does not close stranske/Workflows#123', { repository: 'stranske/Workflows' })],
      [],
    );
    assert.deepEqual(
      [...implementation.extractClosingIssueNumbersFromText('Will not fix stranske/Workflows#123\nCloses stranske/Workflows#456', { repository: 'stranske/Workflows' })],
      [456],
    );
  }
});
