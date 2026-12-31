'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {
  extractClosingIssueNumbersFromText,
  extractIssueSourceFromPull,
} = require('../source_context.js');

const {
  run: templateRun,
  stripPrTemplateContent: templateStripPrTemplateContent,
  parseCheckboxStates: templateParseCheckboxStates,
  mergeCheckboxStates: templateMergeCheckboxStates,
  buildStatusBlock: templateBuildStatusBlock,
} = require('../../../templates/consumer-repo/.github/scripts/agents_pr_meta_update_body.js');

const {
  parseCheckboxStates,
  mergeCheckboxStates,
  ensureChecklist,
  coalesceWrappedChecklist,
  extractBlock,
  fetchConnectorCheckboxStates,
  findUnauthorizedCompletionAuthors,
  buildCompletionAuthorWarningBody,
  upsertCompletionAuthorWarning,
  buildStatusBlock,
  buildPreamble,
  buildSourceContextRepairCommentBody,
  buildSourceContextResolvedCommentBody,
  collectStatusWorkflowRuns,
  isReleasePleasePr,
  resolveExplicitNonIssueWorkflowSourceContext,
  extractExplicitIssueSyncNumbers,
  hasExplicitIssueSyncReference,
  resolveNonIssueWorkflowSourceContextForBodySync,
  resolveSourceContextRepairComment,
  resolveAgentType,
  stripPrTemplateContent,
  augmentContextWithRelatedIssues,
  extractIssueRefsFromText,
  extractContextSectionWithPython,
  upsertBlock,
  stripGeneratedBlocks,
  run,
} = require('../agents_pr_meta_update_body.js');

function workflowRun({
  name,
  headSha = 'head-123',
  status = 'completed',
  conclusion = 'success',
  createdAt = '2026-09-25T00:00:00Z',
  path = '',
  id = 1,
} = {}) {
  return {
    id,
    name,
    head_sha: headSha,
    status,
    conclusion,
    created_at: createdAt,
    path,
    html_url: `https://github.test/actions/runs/${id}`,
  };
}

test('collectStatusWorkflowRuns keeps only exact-head non-observer runs', async () => {
  const github = {
    rest: {
      actions: {
        listWorkflowRunsForRepo: async () => ({
          data: {
            workflow_runs: [
              workflowRun({ name: 'CI', id: 11 }),
              workflowRun({
                name: 'CI',
                headSha: 'stale-head',
                createdAt: '2026-09-25T00:01:00Z',
                id: 12,
              }),
              workflowRun({ name: 'Agents PR Meta Manager', id: 13 }),
              workflowRun({ name: 'Gate', id: 14 }),
            ],
          },
        }),
        listWorkflowRuns: async () => {
          throw new Error('fallback should not run when exact-head Gate exists');
        },
      },
    },
  };

  const runs = await collectStatusWorkflowRuns({
    github, owner: 'stranske', repo: 'Workflows', headSha: 'head-123', core: null,
  });

  assert.deepEqual([...runs.keys()].sort(), ['ci', 'gate']);
  assert.equal(runs.get('ci').id, 11);
  assert.equal(runs.get('gate').id, 14);
});

test('collectStatusWorkflowRuns recovers the last completed dependency contract', async () => {
  const calls = [];
  const github = {
    rest: {
      actions: {
        listWorkflowRunsForRepo: async () => ({
          data: {
            workflow_runs: [
              workflowRun({
                name: 'PR 46 Dependency Repair Contract',
                status: 'in_progress',
                conclusion: null,
                id: 21,
              }),
              workflowRun({ name: 'Gate', id: 22 }),
            ],
          },
        }),
        listWorkflowRuns: async (params) => {
          calls.push(params);
          assert.equal(params.workflow_id, 'pr-46-dependency-repair-contract.yml');
          assert.equal(params.head_sha, 'head-123');
          assert.equal(params.status, 'completed');
          return {
            data: {
              workflow_runs: [workflowRun({
                name: 'PR 46 Dependency Repair Contract',
                path: '.github/workflows/pr-46-dependency-repair-contract.yml',
                createdAt: '2026-09-24T23:59:00Z',
                id: 20,
              })],
            },
          };
        },
      },
    },
  };

  const runs = await collectStatusWorkflowRuns({
    github, owner: 'stranske', repo: 'Workflows', headSha: 'head-123', core: null,
  });

  assert.equal(calls.length, 1);
  assert.equal(runs.get('pr 46 dependency repair contract').id, 20);
  assert.equal(runs.get('pr 46 dependency repair contract').html_url, '');
});

test('collectStatusWorkflowRuns recovers exact-head Gate directly', async () => {
  const calls = [];
  const github = {
    rest: {
      actions: {
        listWorkflowRunsForRepo: async () => ({
          data: { workflow_runs: [workflowRun({ name: 'CI', id: 31 })] },
        }),
        listWorkflowRuns: async (params) => {
          calls.push(params);
          assert.equal(params.workflow_id, 'pr-00-gate.yml');
          assert.equal(params.head_sha, 'head-123');
          return {
            data: {
              workflow_runs: [
                workflowRun({ name: 'Gate', headSha: 'stale-head', id: 32 }),
                workflowRun({ name: 'Gate', id: 33 }),
              ],
            },
          };
        },
      },
    },
  };

  const runs = await collectStatusWorkflowRuns({
    github, owner: 'stranske', repo: 'Workflows', headSha: 'head-123', core: null,
  });

  assert.equal(calls.length, 1);
  assert.equal(runs.get('gate').id, 33);
});

test('extractContextSectionWithPython returns trimmed stdout from python', () => {
  const childProcess = require('node:child_process');
  const original = childProcess.execFileSync;
  childProcess.execFileSync = () => '  ## Context for Agent\n- extracted\n';

  try {
    const result = extractContextSectionWithPython('Issue body', ['Comment body'], null);
    assert.strictEqual(result, '## Context for Agent\n- extracted');
  } finally {
    childProcess.execFileSync = original;
  }
});

test('extractContextSectionWithPython returns empty string on failure', () => {
  const childProcess = require('node:child_process');
  const original = childProcess.execFileSync;
  childProcess.execFileSync = () => {
    throw new Error('python missing');
  };

  const core = {
    warning: () => {},
  };

  try {
    const result = extractContextSectionWithPython('Issue body', [], core);
    assert.strictEqual(result, '');
  } finally {
    childProcess.execFileSync = original;
  }
});

test('parseCheckboxStates extracts checked items from a checkbox list', () => {
  const block = `
- [x] Task one completed
- [ ] Task two pending
- [x] Task three completed
- [ ] Task four pending
  `.trim();

  const states = parseCheckboxStates(block);

  assert.strictEqual(states.size, 2);
  assert.strictEqual(states.get('task one completed'), true);
  assert.strictEqual(states.get('task three completed'), true);
  assert.strictEqual(states.has('task two pending'), false);
});

test('isReleasePleasePr detects release-please release PRs', () => {
  assert.equal(isReleasePleasePr({
    title: 'chore(main): release 1.16.0',
    head: { ref: 'release-please--branches--main' },
    labels: [{ name: 'autorelease: pending' }],
  }), true);

  assert.equal(isReleasePleasePr({
    title: 'Implement regular feature',
    head: { ref: 'codex/feature' },
    labels: [],
  }), false);
});

test('parseCheckboxStates normalizes text by stripping leading dashes', () => {
  const block = `
- [x] - Tests fail if weight bounds...
- [ ] - Existing functionality remains
  `.trim();

  const states = parseCheckboxStates(block);

  assert.strictEqual(states.size, 1);
  assert.strictEqual(states.get('tests fail if weight bounds...'), true);
});

test('parseCheckboxStates handles case-insensitive matching', () => {
  const block = `
- [X] UPPERCASE checked
- [x] lowercase checked
  `.trim();

  const states = parseCheckboxStates(block);

  assert.strictEqual(states.size, 2);
  assert.strictEqual(states.get('uppercase checked'), true);
  assert.strictEqual(states.get('lowercase checked'), true);
});

test('parseCheckboxStates ignores fenced code blocks', () => {
  const block = `
- [x] Real task
\`\`\`md
- [x] Not real
- [ ] Also not real
\`\`\`
- [x] Another task
  `.trim();

  const states = parseCheckboxStates(block);

  assert.strictEqual(states.size, 2);
  assert.strictEqual(states.get('real task'), true);
  assert.strictEqual(states.get('another task'), true);
  assert.strictEqual(states.has('not real'), false);
});

test('parseCheckboxStates returns empty map for empty input', () => {
  assert.deepStrictEqual(parseCheckboxStates(''), new Map());
  assert.deepStrictEqual(parseCheckboxStates(null), new Map());
  assert.deepStrictEqual(parseCheckboxStates(undefined), new Map());
});

test('mergeCheckboxStates restores checked state for unchecked items', () => {
  const newContent = `
- [ ] Task one
- [ ] Task two
- [ ] Task three
  `.trim();

  const existingStates = new Map([
    ['task one', true],
    ['task three', true],
  ]);

  const result = mergeCheckboxStates(newContent, existingStates);

  assert.ok(result.includes('- [x] Task one'));
  assert.ok(result.includes('- [ ] Task two'));
  assert.ok(result.includes('- [x] Task three'));
});

test('mergeCheckboxStates preserves already checked items in new content', () => {
  const newContent = `
- [x] Already checked in new content
- [ ] Unchecked in new
  `.trim();

  const existingStates = new Map([
    ['unchecked in new', true],
  ]);

  const result = mergeCheckboxStates(newContent, existingStates);

  // Already checked stays checked
  assert.ok(result.includes('- [x] Already checked in new content'));
  // Unchecked gets restored
  assert.ok(result.includes('- [x] Unchecked in new'));
});

test('mergeCheckboxStates handles items with leading dashes in text', () => {
  const newContent = `
- [ ] - Tests fail if bounds violated
- [ ] - Functionality remains unchanged
  `.trim();

  const existingStates = new Map([
    ['tests fail if bounds violated', true],
  ]);

  const result = mergeCheckboxStates(newContent, existingStates);

  assert.ok(result.includes('- [x] - Tests fail if bounds violated'));
  assert.ok(result.includes('- [ ] - Functionality remains unchanged'));
});

test('mergeCheckboxStates ignores fenced code blocks', () => {
  const newContent = `
- [ ] Task one
\`\`\`md
- [ ] Code task
\`\`\`
- [ ] Task two
  `.trim();

  const existingStates = new Map([
    ['task one', true],
    ['code task', true],
  ]);

  const result = mergeCheckboxStates(newContent, existingStates);

  assert.ok(result.includes('- [x] Task one'));
  assert.ok(result.includes('- [ ] Code task'));
  assert.ok(result.includes('- [ ] Task two'));
});

test('mergeCheckboxStates returns original content if no existing states', () => {
  const content = '- [ ] Task one\n- [ ] Task two';

  assert.strictEqual(mergeCheckboxStates(content, null), content);
  assert.strictEqual(mergeCheckboxStates(content, new Map()), content);
});

test('mergeCheckboxStates handles real-world acceptance criteria format', () => {
  const prBody = `
#### Acceptance criteria
- [ ] - Tests fail if weight bounds or turnover calculations allow negative weights
- [ ] - Existing functionality remains unchanged outside the stronger test coverage
  `.trim();

  // Agent completes first criterion and posts with checked box
  const agentReply = `
#### Acceptance criteria
- [x] - Tests fail if weight bounds or turnover calculations allow negative weights
- [ ] - Existing functionality remains unchanged outside the stronger test coverage
  `.trim();

  const existingStates = parseCheckboxStates(agentReply);
  assert.strictEqual(existingStates.size, 1);

  // PR-meta refreshes from issue (unchecked) and merges agent's checked state
  const merged = mergeCheckboxStates(prBody, existingStates);

  assert.ok(merged.includes('- [x] - Tests fail if weight bounds or turnover calculations allow negative weights'));
  assert.ok(merged.includes('- [ ] - Existing functionality remains unchanged outside the stronger test coverage'));
});

test('parseCheckboxStates captures numbered checklist completions', () => {
  const block = `
- [x] Same contract as every round in this initiative:
1. [x] Pick the next target by the repo's own coverage-gap ranking
2. [ ] Every new test must FAIL when deliberately broken
3. [x] Real bugs found while writing tests get fixed
  `.trim();

  const states = parseCheckboxStates(block);

  assert.strictEqual(states.get('same contract as every round in this initiative:'), true);
  assert.strictEqual(
    states.get("pick the next target by the repo's own coverage-gap ranking"),
    true,
  );
  assert.strictEqual(
    states.get('real bugs found while writing tests get fixed'),
    true,
  );
  assert.strictEqual(
    states.has('every new test must fail when deliberately broken'),
    false,
  );
});

test('mergeCheckboxStates restores numbered contract checklist items across refresh', () => {
  // Issue-driven refresh normalises numbered acceptance lines to unchecked.
  const refreshedFromIssue = `
- [x] Same contract as every round in this initiative:
1. [ ] Pick the next target by the repo's own coverage-gap ranking
2. [ ] Every new test must FAIL when deliberately broken
3. [ ] Real bugs found while writing tests get fixed
4. [ ] Low blast radius only
5. [ ] One PR per logical chunk of work.
  `.trim();

  const priorPrBody = `
- [x] Same contract as every round in this initiative:
1. [x] Pick the next target by the repo's own coverage-gap ranking
2. [x] Every new test must FAIL when deliberately broken
3. [x] Real bugs found while writing tests get fixed
4. [x] Low blast radius only
5. [x] One PR per logical chunk of work.
  `.trim();

  const existingStates = parseCheckboxStates(priorPrBody);
  assert.strictEqual(existingStates.size, 6);

  const merged = mergeCheckboxStates(refreshedFromIssue, existingStates);

  assert.ok(merged.includes('1. [x] Pick the next target by the repo\'s own coverage-gap ranking'));
  assert.ok(merged.includes('2. [x] Every new test must FAIL when deliberately broken'));
  assert.ok(merged.includes('3. [x] Real bugs found while writing tests get fixed'));
  assert.ok(merged.includes('4. [x] Low blast radius only'));
  assert.ok(merged.includes('5. [x] One PR per logical chunk of work.'));
  // Already-checked dash parent stays checked and is not rewritten as a dash mismatch
  assert.ok(merged.includes('- [x] Same contract as every round in this initiative:'));
});

test('numbered checklist parsing accepts tabs and multiple spaces in source and template', () => {
  for (const [name, parse] of [
    ['source', parseCheckboxStates],
    ['template', templateParseCheckboxStates],
  ]) {
    for (const bullet of ['1.', '12)']) {
      for (const spacing of [' ', '  ', '\t']) {
        const block = [
          `  ${bullet}${spacing}[X] Completed task`,
          `${bullet}${spacing}[ ] Pending task`,
          '```markdown',
          `${bullet}${spacing}[x] Example only`,
          '```',
        ].join('\n');
        assert.deepEqual(
          parse(block),
          new Map([['completed task', true]]),
          `${name}: ${JSON.stringify(bullet + spacing)}`,
        );
      }
    }
  }
});

test('numbered checklist merging retains its single-space boundary in source and template', () => {
  const states = new Map([['completed task', true], ['example only', true]]);
  for (const [name, merge] of [
    ['source', mergeCheckboxStates],
    ['template', templateMergeCheckboxStates],
  ]) {
    for (const bullet of ['1.', '12)']) {
      for (const spacing of [' ', '  ', '\t']) {
        const lines = [
          `  ${bullet}${spacing}[ ] Completed task`,
          `${bullet}${spacing}[ ] Pending task`,
          `${bullet}${spacing}[x] Already complete`,
          '```markdown',
          `${bullet}${spacing}[ ] Example only`,
          '```',
        ];
        const content = lines.join('\n');
        // Characterize the existing regex boundary; widening it is a separate repair.
        const expected = [...lines];
        if (spacing === ' ') {
          expected[0] = `  ${bullet} [x] Completed task`;
        }
        const merged = merge(content, states);
        assert.equal(merged, expected.join('\n'), `${name}: ${JSON.stringify(bullet + spacing)}`);
        assert.equal(merge(merged, states), merged, `${name}: repeated refresh preserves state`);
      }
    }
  }
});

test('ensureChecklist adds checkbox prefix to plain text lines', () => {
  const text = 'Task one\nTask two\nTask three';
  const result = ensureChecklist(text);

  assert.strictEqual(result, '- [ ] Task one\n- [ ] Task two\n- [ ] Task three');
});

test('ensureChecklist preserves existing checkbox formatting', () => {
  const text = '- [x] Completed task\n- [ ] Pending task';
  const result = ensureChecklist(text);

  assert.strictEqual(result, '- [x] Completed task\n- [ ] Pending task');
});

test('ensureChecklist preserves HTML comments without adding checkboxes', () => {
  const text = '<!-- Incomplete tasks from original issue -->\n- [x] Completed task\n- [ ] Pending task';
  const result = ensureChecklist(text);

  assert.strictEqual(result, '<!-- Incomplete tasks from original issue -->\n- [x] Completed task\n- [ ] Pending task');
});

test('ensureChecklist preserves section headers without adding checkboxes', () => {
  const text = '## Tasks\n- [ ] Task one';
  const result = ensureChecklist(text);

  assert.strictEqual(result, '## Tasks\n- [ ] Task one');
});

test('ensureChecklist preserves wrapped list item lines', () => {
  const text = '- Task one with a long description\n  that continues here\n- [ ] Task two';
  const result = ensureChecklist(text);

  assert.strictEqual(result, '- [ ] Task one with a long description\n  that continues here\n- [ ] Task two');
});

test('coalesceWrappedChecklist merges continuation lines with joiners', () => {
  const text = '- [ ] Add unit tests for FallbackChainProvider that pass quality_context and\n' +
    '- [ ] assert it reaches the target provider.\n' +
    '- [ ] Add regression tests for analysis_text_length < 50 with has_work_evidence\n' +
    '- [ ] enabled so confidence does not exceed the cap.\n' +
    '- [ ] Tests verify quality_context is passed to active providers in\n' +
    '- [ ] FallbackChainProvider.';
  const result = coalesceWrappedChecklist(text);

  assert.strictEqual(
    result,
    '- [ ] Add unit tests for FallbackChainProvider that pass quality_context and assert it reaches the target provider.\n' +
      '- [ ] Add regression tests for analysis_text_length < 50 with has_work_evidence enabled so confidence does not exceed the cap.\n' +
      '- [ ] Tests verify quality_context is passed to active providers in FallbackChainProvider.'
  );
});

test('ensureChecklist returns placeholder for empty input', () => {
  assert.strictEqual(ensureChecklist(''), '- [ ] —');
  assert.strictEqual(ensureChecklist('   '), '- [ ] —');
  assert.strictEqual(ensureChecklist(null), '- [ ] —');
});

test('extractBlock extracts content between markers', () => {
  const body = `
Some preamble text

<!-- auto-status-summary:start -->
#### Tasks
- [ ] Task one
- [x] Task two
<!-- auto-status-summary:end -->

Some footer text
  `.trim();

  const block = extractBlock(body, 'auto-status-summary');

  assert.ok(block.includes('#### Tasks'));
  assert.ok(block.includes('- [ ] Task one'));
  assert.ok(block.includes('- [x] Task two'));
});

test('extractBlock returns empty string if markers not found', () => {
  assert.strictEqual(extractBlock('no markers here', 'auto-status-summary'), '');
  assert.strictEqual(extractBlock('', 'auto-status-summary'), '');
  assert.strictEqual(extractBlock(null, 'auto-status-summary'), '');
});

// ========== stripPrTemplateContent tests ==========

const managedMarkerOrders = [
  ['pr-preamble'],
  ['auto-status-summary'],
  ['pr-preamble', 'auto-status-summary'],
  ['auto-status-summary', 'pr-preamble'],
];

function managedBlocks(markers) {
  return markers.map((marker) =>
    `<!-- ${marker}:start -->\nManaged content\n<!-- ${marker}:end -->`
  ).join('\n\n');
}

test('stripPrTemplateContent preserves checkbox-bearing content before pr-preamble marker', () => {
  const body = `# Summary

One sentence.

## Checklist

- [ ] Does NOT touch protected paths

## Labels

Add labels.

<!-- pr-preamble:start -->
<!-- pr-preamble:end -->

<!-- auto-status-summary:start -->
## Automated Status Summary
<!-- auto-status-summary:end -->`;

  const result = stripPrTemplateContent(body);
  
  assert.equal(result, body);
});

test('stripPrTemplateContent preserves an author description without checklist items before managed markers', async (t) => {
  const prose = '# What happened\n\nFixed the body sync.\n\n1. Evidence preserved.\n2. Tests rerun.\n\n';
  for (const [name, strip] of [
    ['Workflows source', stripPrTemplateContent],
    ['consumer template', templateStripPrTemplateContent],
  ]) {
    await t.test(name, () => {
      for (const markers of managedMarkerOrders) {
        const body = prose + managedBlocks(markers);
        assert.equal(strip(body), body, `Marker order: ${markers.join(', ')}`);
      }
    });
  }
});

test('stripPrTemplateContent drops an unfilled PR template before managed markers', async (t) => {
  for (const [name, strip, directory] of [
    ['Workflows source', stripPrTemplateContent, path.resolve(__dirname, '../..')],
    ['consumer template', templateStripPrTemplateContent,
      path.resolve(__dirname, '../../../templates/consumer-repo/.github')],
  ]) {
    await t.test(name, () => {
      const template = fs.readFileSync(path.join(directory, 'PULL_REQUEST_TEMPLATE.md'), 'utf8');
      for (const markers of managedMarkerOrders) {
        const managed = managedBlocks(markers);
        for (const prefix of [template, ` \n<!-- Template hint\ncontinued -->\n${template}\n\t`]) {
          assert.equal(strip(prefix + '\n' + managed), managed, `Marker order: ${markers.join(', ')}`);
        }
      }
    });
  }
});

test('the PR template skeleton constant matches .github/PULL_REQUEST_TEMPLATE.md', async (t) => {
  for (const [name, directory] of [
    ['Workflows source', path.resolve(__dirname, '../..')],
    ['consumer template', path.resolve(__dirname, '../../../templates/consumer-repo/.github')],
  ]) {
    await t.test(name, () => {
      const { PR_TEMPLATE_SKELETON_LINES, stripPrTemplateControls } = require(
        path.join(directory, 'scripts/issue_scope_parser.js')
      );
      const template = fs.readFileSync(path.join(directory, 'PULL_REQUEST_TEMPLATE.md'), 'utf8');
      const remaining = stripPrTemplateControls(template).replace(/<!--[\s\S]*?-->/g, '');
      const lines = remaining.split('\n').map((line) => line.trim()).filter(Boolean);
      assert.ok(lines.length > 0, 'the shipped template must have visible skeleton lines');
      const skeleton = template.replace(/<!--[\s\S]*?-->/g, '').split('\n')
        .map((line) => line.trim()).filter((line) => line && !/^- \[[ xX]\]/.test(line));
      assert.deepEqual(skeleton, PR_TEMPLATE_SKELETON_LINES,
        'the complete shipped skeleton must match the exported constant');
      assert.deepEqual(lines, stripPrTemplateControls(PR_TEMPLATE_SKELETON_LINES.join('\n'))
        .split('\n').map((line) => line.trim()).filter(Boolean));
    });
  }
});

test('stripPrTemplateContent preserves incomplete, reordered and repeated skeleton lines', async (t) => {
  const prefixes = [
    '## Summary\n\n',
    '## Summary\n\n## Testing\n\n',
    '## Workflow Source\nNotes:\n## Testing\n## Summary\n\n',
    '## Workflow Source\nNotes:\n## Summary\n## Summary\n## Testing\n\n',
  ];
  for (const [name, strip] of [
    ['Workflows source', stripPrTemplateContent],
    ['consumer template', templateStripPrTemplateContent],
  ]) {
    await t.test(name, () => {
      for (const prefix of prefixes) {
        for (const markers of managedMarkerOrders) {
          const body = prefix + managedBlocks(markers);
          assert.equal(strip(body), body, `Author prefix: ${prefix}`);
          assert.equal(strip(strip(body)), body, 'repeated cleanup must preserve the prefix');
        }
      }
    });
  }
});

test('an author description containing only partial template headings survives two body syncs', async (t) => {
  for (const [name, sync] of [['Workflows source', run], ['consumer template', templateRun]]) {
    await t.test(name, async (t) => {
      for (const description of ['## Summary', '## Summary\n\n## Testing']) {
        await t.test(description, async () => {
          const bodies = await assertIssueSyncPreservesIntent(sync, {
            body: description,
            head: { sha: 'abc123', ref: 'codex/issue-123' },
          }, true);
          for (const body of bodies) {
            const markerIndex = body.indexOf('<!-- pr-preamble:start -->');
            assert.equal(body.slice(0, markerIndex), description + '\n\n');
          }
        });
      }
    });
  }
});

test('an author description survives two body syncs', async (t) => {
  const description = '# Evidence\n\nVerified the fix.\n\n1. RED before repair.\n2. GREEN after repair.';
  for (const [name, sync] of [['Workflows source', run], ['consumer template', templateRun]]) {
    await t.test(name, async () => {
      const bodies = await assertIssueSyncPreservesIntent(sync, {
        body: description,
        head: { sha: 'abc123', ref: 'codex/issue-123' },
      }, true);
      for (const body of bodies) {
        const markerIndex = body.indexOf('<!-- pr-preamble:start -->');
        assert.ok(markerIndex > 0, 'the author description must precede the managed blocks');
        assert.equal(body.slice(0, markerIndex), description + '\n\n');
        assert.ok(extractBlock(body, 'auto-status-summary'), 'the status must also be synced');
      }
    });
  }
});

test('an unfilled PR template is removed on the second body sync in source and consumer templates', async (t) => {
  for (const [name, sync, directory] of [
    ['Workflows source', run, path.resolve(__dirname, '../..')],
    ['consumer template', templateRun,
      path.resolve(__dirname, '../../../templates/consumer-repo/.github')],
  ]) {
    await t.test(name, async () => {
      const template = fs.readFileSync(path.join(directory, 'PULL_REQUEST_TEMPLATE.md'), 'utf8');
      const [firstBody, secondBody] = await assertIssueSyncPreservesIntent(sync, {
        body: template,
        head: { sha: 'abc123', ref: 'codex/issue-123' },
      }, true);
      assert.ok(firstBody.startsWith(template.trimEnd() + '\n\n'),
        'the first sync appends managed blocks after the original template');
      assert.ok(secondBody.startsWith('<!-- pr-preamble:start -->'),
        'the second sync removes the positively identified empty template');
      assert.ok(extractBlock(secondBody, 'pr-preamble'), 'the preamble must remain');
      assert.ok(extractBlock(secondBody, 'auto-status-summary'), 'the status must remain');
    });
  }
});

test('filled PR template sections survive two body syncs in source and consumer templates', async (t) => {
  for (const [name, sync, directory] of [
    ['Workflows source', run, path.resolve(__dirname, '../..')],
    ['consumer template', templateRun,
      path.resolve(__dirname, '../../../templates/consumer-repo/.github')],
  ]) {
    await t.test(name, async (t) => {
      const template = fs.readFileSync(path.join(directory, 'PULL_REQUEST_TEMPLATE.md'), 'utf8');
      const { stripPrTemplateControls } = require(path.join(directory, 'scripts/issue_scope_parser.js'));
      for (const section of ['Notes:', '## Summary', '## Testing']) {
        await t.test(section, async () => {
          const authored = 'Author evidence without checklist items.\n\n1. First observation.\n2. Second observation.';
          const filled = template.replace(section, `${section}\n${authored}`);
          const bodies = await assertIssueSyncPreservesIntent(sync, {
            body: filled,
            head: { sha: 'abc123', ref: 'codex/issue-123' },
          }, true);
          for (const [index, body] of bodies.entries()) {
            const expected = index === 0 ? filled : stripPrTemplateControls(filled);
            const markerIndex = body.indexOf('<!-- pr-preamble:start -->');
            assert.equal(body.slice(0, markerIndex), expected.trimEnd() + '\n\n');
            assert.ok(body.includes(authored), 'author evidence must remain verbatim');
          }
        });
      }
    });
  }
});

test('stripPrTemplateContent preserves filled summary and testing sections', () => {
  const template = fs.readFileSync(path.resolve(__dirname, '../../PULL_REQUEST_TEMPLATE.md'), 'utf8');
  const managed = '<!-- auto-status-summary:start -->\nStatus\n<!-- auto-status-summary:end -->';
  const { stripPrTemplateControls } = require('../issue_scope_parser');
  for (const filled of [
    template.replace('## Summary', '## Summary\nAuthor implementation detail.'),
    template.replace('## Testing', '## Testing\nnode --test passes'),
    template.replace('Notes:', 'Notes:\nAuthor source detail.'),
  ]) {
    assert.equal(stripPrTemplateContent(filled + managed), stripPrTemplateControls(filled) + managed);
  }
});

test('stripPrTemplateContent preserves arbitrary text and fenced examples', () => {
  for (const prefix of ['Template junk here\n\n', '```html\n<!-- example -->\n```\n', '## Summary\nUnknown skeleton text\n']) {
    const managed = '<!-- auto-status-summary:start -->\nStatus\n<!-- auto-status-summary:end -->';
    assert.equal(stripPrTemplateContent(prefix + managed), prefix + managed);
  }
});

test('stripPrTemplateContent removes template choices while preserving author prose', async (t) => {
  const prefix = [
    '## Workflow Source',
    'Started from:',
    '- [x] GitHub issue: #123',
    'Automation intent:',
    '- [x] Keepalive may manage this PR',
    'Notes:',
    'Author context without checklist items.',
    '<!-- Author evidence annotation -->',
    '',
    '## Summary',
    '1. Preserve the reported failure.',
    '2. Keep the supporting evidence.',
    '',
    '## Testing',
    'The regression suite passes.',
    '',
    '',
  ].join('\n');
  const expectedPrefix = [
    '## Workflow Source',
    'Notes:',
    'Author context without checklist items.',
    '<!-- Author evidence annotation -->',
    '',
    '## Summary',
    '1. Preserve the reported failure.',
    '2. Keep the supporting evidence.',
    '',
    '## Testing',
    'The regression suite passes.',
    '',
    '',
  ].join('\n');
  for (const [name, strip] of [
    ['Workflows source', stripPrTemplateContent],
    ['consumer template', templateStripPrTemplateContent],
  ]) {
    await t.test(name, () => {
      for (const markers of managedMarkerOrders) {
        const managed = managedBlocks(markers);
        const expected = expectedPrefix + managed;
        for (const inputPrefix of [prefix, prefix.replace(/\n/g, '\r\n')]) {
          const result = strip(inputPrefix + managed);
          assert.equal(result, expected, `Marker order: ${markers.join(', ')}`);
          assert.equal(strip(result), expected, 'a second cleanup must preserve the author text');
        }
      }
    });
  }
});

test('stripPrTemplateContent preserves body if no markers present', () => {
  const body = 'Just a normal PR body with no markers';
  const result = stripPrTemplateContent(body);
  assert.strictEqual(result, body);
});

test('stripPrTemplateContent preserves body if markers are at start', () => {
  const body = `<!-- pr-preamble:start -->
Content here
<!-- pr-preamble:end -->`;
  
  const result = stripPrTemplateContent(body);
  assert.strictEqual(result, body);
});

test('stripPrTemplateContent handles empty and null input', () => {
  assert.strictEqual(stripPrTemplateContent(''), '');
  assert.strictEqual(stripPrTemplateContent(null), '');
  assert.strictEqual(stripPrTemplateContent(undefined), '');
});

test('buildPreamble preserves source issue metadata and closing reference', () => {
  const result = buildPreamble({
    issueNumber: 1881,
    summary: 'Summary text',
  });

  assert.ok(result.includes('<!-- meta:issue:1881 -->'));
  assert.ok(result.includes('> **Source:** Issue #1881'));
  assert.ok(result.includes('Closes #1881'));
  assert.ok(result.includes('## Summary\nSummary text'));
});

test('buildPreamble does not close active campaign issues', () => {
  const result = buildPreamble({
    issueNumber: 1836,
    summary: 'Campaign source fix',
    sourceIssue: {
      labels: [
        { name: 'campaign:sync-dependabot' },
        { name: 'campaign:active' },
      ],
    },
  });

  assert.ok(result.includes('<!-- meta:issue:1836 -->'));
  assert.ok(result.includes('> **Source:** Issue #1836'));
  assert.ok(result.includes('Related to campaign issue #1836'));
  assert.ok(!result.includes('Closes #1836'));
});

test('buildPreamble does not emit Closes #6318 until runner workflow A3 and A4 are complete', () => {
  const blocked = buildPreamble({
    issueNumber: 6318,
    owner: 'stranske',
    repo: 'Workflows',
    summary: 'Hosted runner evidence tracking',
  });

  assert.match(blocked, /Refs #6318/);
  assert.doesNotMatch(blocked, /Closes #6318/);

  const allowed = buildPreamble({
    issueNumber: 6318,
    owner: 'stranske',
    repo: 'Workflows',
    summary: 'Hosted runner evidence tracking',
    runnerWorkflowClosureAllowed: true,
  });

  assert.match(allowed, /Closes #6318/);
});

test('buildPreamble closes unrelated consumer issue #6318 without Workflows runner tracking', () => {
  const result = buildPreamble({
    issueNumber: 6318,
    owner: 'stranske',
    repo: 'Counter_Risk',
    summary: 'Unrelated consumer issue',
  });

  assert.match(result, /Closes #6318/);
  assert.doesNotMatch(result, /Refs #6318/);
});

test('buildSourceContextRepairCommentBody explains non-issue source options', () => {
  const result = buildSourceContextRepairCommentBody(55);

  assert.ok(result.includes('<!-- missing-issue-warning -->'));
  assert.ok(result.includes('PR #55 needs either a linked GitHub issue or one valid non-issue Workflow Source'));
  assert.ok(result.includes('<!-- workflow-source:local_request -->'));
  assert.ok(result.includes('workflow:source-direct-pr'));
  assert.ok(result.includes('workflow:no-automation'));
});

test('buildSourceContextResolvedCommentBody retires stale source repair comments', () => {
  const result = buildSourceContextResolvedCommentBody(55, {
    sourceType: 'local_request',
    sourceRef: 'codex-thread-2026-04-26',
  });

  assert.ok(result.includes('<!-- missing-issue-warning -->'));
  assert.ok(result.includes('PR #55 now has valid workflow source context'));
  assert.ok(result.includes('local_request'));
  assert.ok(result.includes('codex-thread-2026-04-26'));
  assert.ok(result.includes('No linked GitHub issue is required'));
});

test('buildSourceContextResolvedCommentBody explains sync-campaign source context', () => {
  const result = buildSourceContextResolvedCommentBody(956, {
    sourceType: 'sync_campaign',
    sourceRef: 'stranske/Travel-Plan-Permission#956',
    lifecycle: 'consumer-sync',
    automation: 'verify-follow-up',
  });

  assert.ok(result.includes('origin=sync_campaign'));
  assert.ok(result.includes('ref=stranske/Travel-Plan-Permission#956'));
  assert.ok(result.includes('lifecycle=consumer-sync'));
  assert.ok(result.includes('automation=verify-follow-up'));
  assert.ok(result.includes('No linked GitHub issue is required'));
});

test('buildSourceContextResolvedCommentBody explains issue-backed source context', () => {
  const result = buildSourceContextResolvedCommentBody(123, {
    sourceType: 'github_issue',
    issueNumber: 456,
    sourceRef: '#456',
    requiresIssue: true,
  });

  assert.ok(result.includes('origin=github_issue'));
  assert.ok(result.includes('ref=#456'));
  assert.ok(result.includes('A linked GitHub issue is present'));
  assert.ok(!result.includes('No linked GitHub issue is required'));
});

test('buildSourceContextResolvedCommentBody does not claim missing issue is present', () => {
  const result = buildSourceContextResolvedCommentBody(123, {
    sourceType: 'github_issue',
    requiresIssue: true,
  });

  assert.ok(!result.includes('A linked GitHub issue is present'));
  assert.ok(result.includes('A linked GitHub issue is required but was not detected'));
});

test('resolveExplicitNonIssueWorkflowSourceContext preserves explicit automation source despite stale issue preamble', () => {
  const context = resolveExplicitNonIssueWorkflowSourceContext({
    body: [
      '<!-- pr-preamble:start -->',
      '<!-- meta:issue:1940 -->',
      '> **Source:** Issue #1940',
      '',
      'Closes #1940',
      '<!-- pr-preamble:end -->',
      '',
      '<!-- workflow-source:automation_run -->',
      '<!-- workflow-source-ref:workflows-system-review-2 slice 112 -->',
      '<!-- workflow-lifecycle:implementation_slice -->',
      '<!-- workflow-automation:optional_local_or_remote -->',
    ].join('\n'),
  });

  assert.deepEqual(context, {
    sourceType: 'automation_run',
    issueNumber: null,
    sourceRef: 'workflows-system-review-2 slice 112',
    lifecycle: 'implementation_slice',
    automation: 'optional_local_or_remote',
    isKnown: true,
    isValid: true,
    isExplicit: true,
    requiresIssue: false,
  });
});

test('resolveExplicitNonIssueWorkflowSourceContext ignores source issue markers', () => {
  const context = resolveExplicitNonIssueWorkflowSourceContext({
    body: [
      '<!-- workflow-source:github_issue -->',
      '<!-- workflow-source-ref:#123 -->',
    ].join('\n'),
  });

  assert.equal(context, null);
});

test('resolveNonIssueWorkflowSourceContextForBodySync preserves explicit issue-sourced sync precedence', () => {
  const context = resolveNonIssueWorkflowSourceContextForBodySync({
    body: [
      'Closes #123',
      '<!-- workflow-source:local_request -->',
      '<!-- workflow-source-ref:codex-thread-2026-04-26 -->',
    ].join('\n'),
  });

  assert.equal(context, null);
});

test('resolveNonIssueWorkflowSourceContextForBodySync yields to meta issue markers', () => {
  const context = resolveNonIssueWorkflowSourceContextForBodySync({
    body: [
      '<!-- meta:issue:123 -->',
      '<!-- workflow-source:local_request -->',
      '<!-- workflow-source-ref:codex-thread-2026-04-26 -->',
    ].join('\n'),
  });

  assert.equal(context, null);
});

test('hasExplicitIssueSyncReference ignores heuristic issue-number sources', () => {
  assert.equal(
    hasExplicitIssueSyncReference({
      title: 'Review follow-up',
      body: 'Review follow-up from PR #123',
      head: { ref: 'codex/issue-123' },
    }),
    false,
  );
  assert.equal(hasExplicitIssueSyncReference({ body: 'Closes #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'Fix issue #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'Fixes issue #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'Related to #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'Related to issue #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'Related to campaign issue #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'Refs #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'References issue #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'source issue #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'Issue #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: '> **Source:** Issue #123' }), true);
  assert.equal(hasExplicitIssueSyncReference({ body: 'Known issue #123 blocks this PR' }), false);
  assert.equal(hasExplicitIssueSyncReference({ body: 'No issue #123 is linked' }), false);
  assert.equal(hasExplicitIssueSyncReference({ body: 'This issue only mentions review follow-up PR #123' }), false);
  assert.equal(hasExplicitIssueSyncReference({ body: 'refs in this paragraph mention PR #123' }), false);
  assert.equal(hasExplicitIssueSyncReference({ body: '<!-- meta:issue:123 -->' }), true);
});

test('extractExplicitIssueSyncNumbers returns only explicit issue references', () => {
  assert.deepEqual(
    Array.from(extractExplicitIssueSyncNumbers({
      title: 'Review follow-up',
      body: 'Closes #123\nReferences issue #456\nRefs #234\nRelated to campaign issue #345\n> **Source:** Issue #678\n<!-- meta:issue:567 -->\nReview follow-up from PR #789',
    })).sort((a, b) => a - b),
    [123, 234, 345, 456, 567, 678],
  );
});

test('resolveNonIssueWorkflowSourceContextForBodySync preserves non-issue markers for heuristic issue numbers', () => {
  const branchHeuristicContext = resolveNonIssueWorkflowSourceContextForBodySync({
    body: [
      '<!-- workflow-source:local_request -->',
      '<!-- workflow-source-ref:codex-thread-2026-04-26 -->',
    ].join('\n'),
    head: { ref: 'codex/issue-123' },
    title: 'Follow-up',
  });

  assert.equal(branchHeuristicContext.sourceType, 'local_request');
  assert.equal(branchHeuristicContext.sourceRef, 'codex-thread-2026-04-26');

  const prReferenceContext = resolveNonIssueWorkflowSourceContextForBodySync({
    body: [
      'Review follow-up from PR #123',
      '<!-- workflow-source:review_followup -->',
      '<!-- workflow-source-ref:PR #123 -->',
    ].join('\n'),
  });

  assert.equal(prReferenceContext.sourceType, 'review_followup');
  assert.equal(prReferenceContext.sourceRef, 'PR #123');
});

test('resolveNonIssueWorkflowSourceContextForBodySync preserves explicit non-issue markers without issue number', () => {
  const context = resolveNonIssueWorkflowSourceContextForBodySync({
    body: [
      '<!-- workflow-source:local_request -->',
      '<!-- workflow-source-ref:codex-thread-2026-04-26 -->',
    ].join('\n'),
    head: { ref: 'codex/local-request' },
    title: 'Follow-up',
  });

  assert.equal(context.sourceType, 'local_request');
  assert.equal(context.sourceRef, 'codex-thread-2026-04-26');
});

test('resolveNonIssueWorkflowSourceContextForBodySync yields to explicit issue references', () => {
  const context = resolveNonIssueWorkflowSourceContextForBodySync({
    body: [
      'Closes #123',
      '<!-- workflow-source:local_request -->',
      '<!-- workflow-source-ref:codex-thread-2026-04-26 -->',
    ].join('\n'),
  });

  assert.equal(context, null);
});

test('resolveNonIssueWorkflowSourceContextForBodySync preserves non-issue markers when explicit issue differs', () => {
  const context = resolveNonIssueWorkflowSourceContextForBodySync(
    {
      body: [
        'Closes #123',
        '<!-- workflow-source:local_request -->',
        '<!-- workflow-source-ref:codex-thread-2026-04-26 -->',
      ].join('\n'),
      head: { ref: 'codex/issue-99' },
    },
    99,
  );

  assert.equal(context.sourceType, 'local_request');
  assert.equal(context.sourceRef, 'codex-thread-2026-04-26');
});

test('resolveNonIssueWorkflowSourceContextForBodySync separates related and closing issue targets', () => {
  const sourceBody = [
    '<!-- workflow-source:local_request -->',
    '<!-- workflow-source-ref:codex-thread-2026-04-26 -->',
    'left to issue #123',
  ].join('\n');
  const expectedContext = resolveExplicitNonIssueWorkflowSourceContext({ body: sourceBody });

  for (const intent of ['Closes #456', '<!-- meta:issue:456 -->']) {
    for (const pull of [
      { body: `${sourceBody}\n${intent}` },
      { body: sourceBody, title: intent },
    ]) {
      assert.deepEqual(
        [...extractExplicitIssueSyncNumbers(pull)].sort((a, b) => a - b),
        [123, 456],
        'the explicit-reference helper must still include both issues',
      );
      assert.equal(hasExplicitIssueSyncReference(pull), true);
      assert.deepEqual(resolveNonIssueWorkflowSourceContextForBodySync(pull, 123), expectedContext);
      assert.equal(resolveNonIssueWorkflowSourceContextForBodySync(pull, 456), null);
      assert.equal(resolveNonIssueWorkflowSourceContextForBodySync(pull), null);
    }
  }
});

test('resolveSourceContextRepairComment updates an existing warning once', async () => {
  const calls = { update: 0, body: '' };
  const github = {
    rest: {
      issues: {
        updateComment: async ({ comment_id, body }) => {
          assert.strictEqual(comment_id, 99);
          calls.update += 1;
          calls.body = body;
        },
      },
    },
  };

  const updated = await resolveSourceContextRepairComment({
    github,
    owner: 'octo',
    repo: 'demo',
    prNumber: 55,
    comments: [{ id: 99, body: '<!-- missing-issue-warning -->\nold warning' }],
    sourceContext: { sourceType: 'local_request', sourceRef: 'codex-thread-2026-04-26' },
    core: { info: () => {} },
  });

  assert.strictEqual(updated, true);
  assert.strictEqual(calls.update, 1);
  assert.ok(calls.body.includes('Workflow source detected'));
});

test('resolveSourceContextRepairComment skips when no warning exists', async () => {
  const github = {
    rest: {
      issues: {
        updateComment: async () => {
          throw new Error('should not update');
        },
      },
    },
  };

  const updated = await resolveSourceContextRepairComment({
    github,
    owner: 'octo',
    repo: 'demo',
    prNumber: 55,
    comments: [],
    sourceContext: { sourceType: 'local_request' },
    core: { info: () => {} },
  });

  assert.strictEqual(updated, false);
});

test('run resolves stale repair warning for valid no-automation workflow source', async () => {
  const calls = {
    listComments: 0,
    updateComment: 0,
    updateCommentBody: '',
    issueGet: 0,
    pullUpdate: 0,
  };
  const github = {
    paginate: async () => {
      calls.listComments += 1;
      return [{ id: 99, body: '<!-- missing-issue-warning -->\nstale warning' }];
    },
    rest: {
      pulls: {
        get: async () => ({
          data: {
            number: 55,
            state: 'open',
            title: 'Manual workflow source',
            body: [
              '## Workflow Source',
              '',
              'Started from:',
              '- [x] Do not automate',
            ].join('\n'),
            head: { sha: 'abc123', ref: 'manual/no-automation' },
            labels: [],
          },
        }),
        update: async () => {
          calls.pullUpdate += 1;
        },
      },
      issues: {
        get: async () => {
          calls.issueGet += 1;
          throw new Error('should not fetch an issue');
        },
        listComments: {},
        updateComment: async ({ body }) => {
          calls.updateComment += 1;
          calls.updateCommentBody = body;
        },
      },
    },
  };
  const failures = [];
  const core = {
    info: () => {},
    debug: () => {},
    warning: () => {},
    error: () => {},
    setFailed: (message) => failures.push(message),
  };

  await run({
    github,
    context: {
      repo: { owner: 'octo', repo: 'demo' },
      eventName: 'pull_request',
      payload: {
        pull_request: {
          number: 55,
          head: { sha: 'abc123' },
        },
      },
    },
    core,
    inputs: {},
  });

  assert.deepEqual(failures, []);
  assert.strictEqual(calls.listComments, 1);
  assert.strictEqual(calls.updateComment, 1);
  assert.strictEqual(calls.issueGet, 0);
  assert.strictEqual(calls.pullUpdate, 0);
  assert.match(calls.updateCommentBody, /origin=manual_remote/);
  assert.match(calls.updateCommentBody, /no_automation=true/);
});

test('run resolves stale repair warning for no-automation PRs with linked issues', async () => {
  const calls = {
    listComments: 0,
    updateComment: 0,
    updateCommentBody: '',
    issueGet: 0,
    pullUpdate: 0,
  };
  const github = {
    paginate: async () => {
      calls.listComments += 1;
      return [{ id: 99, body: '<!-- missing-issue-warning -->\nstale warning' }];
    },
    rest: {
      pulls: {
        get: async () => ({
          data: {
            number: 55,
            state: 'open',
            title: 'Manual issue follow-up',
            body: 'Closes #123',
            head: { sha: 'abc123', ref: 'manual/no-automation' },
            labels: [{ name: 'workflow:no-automation' }],
          },
        }),
        update: async () => {
          calls.pullUpdate += 1;
        },
      },
      issues: {
        get: async () => {
          calls.issueGet += 1;
          throw new Error('should not fetch an issue');
        },
        listComments: {},
        updateComment: async ({ body }) => {
          calls.updateComment += 1;
          calls.updateCommentBody = body;
        },
      },
    },
  };
  const failures = [];
  const core = {
    info: () => {},
    debug: () => {},
    warning: () => {},
    error: () => {},
    setFailed: (message) => failures.push(message),
  };

  await run({
    github,
    context: {
      repo: { owner: 'octo', repo: 'demo' },
      eventName: 'pull_request',
      payload: {
        pull_request: {
          number: 55,
          head: { sha: 'abc123' },
        },
      },
    },
    core,
    inputs: {},
  });

  assert.deepEqual(failures, []);
  assert.strictEqual(calls.listComments, 1);
  assert.strictEqual(calls.updateComment, 1);
  assert.strictEqual(calls.issueGet, 0);
  assert.strictEqual(calls.pullUpdate, 0);
  assert.match(calls.updateCommentBody, /origin=github_issue/);
  assert.match(calls.updateCommentBody, /A linked GitHub issue is present/);
  assert.match(calls.updateCommentBody, /no_automation=true/);
});

test('run skips release-please PR body updates', async () => {
  const calls = {
    pullGet: 0,
    pullUpdate: 0,
    issueGet: 0,
  };
  const github = {
    rest: {
      pulls: {
        get: async () => {
          calls.pullGet += 1;
          return {
            data: {
              number: 55,
              state: 'open',
              title: 'chore(main): release 1.16.0',
              body: '<!-- pr-preamble:start -->\n<!-- meta:issue:2367 -->\n<!-- pr-preamble:end -->',
              head: { sha: 'abc123', ref: 'release-please--branches--main' },
              base: { ref: 'main' },
              labels: [{ name: 'autorelease: pending' }],
            },
          };
        },
        update: async () => {
          calls.pullUpdate += 1;
        },
      },
      issues: {
        get: async () => {
          calls.issueGet += 1;
          throw new Error('should not fetch an issue for release-please PRs');
        },
      },
    },
  };
  const failures = [];
  const messages = [];
  const core = {
    info: (message) => messages.push(message),
    debug: () => {},
    warning: () => {},
    error: () => {},
    setFailed: (message) => failures.push(message),
  };

  await run({
    github,
    context: {
      repo: { owner: 'octo', repo: 'demo' },
      eventName: 'pull_request',
      payload: {
        pull_request: {
          number: 55,
          head: { sha: 'abc123' },
        },
      },
    },
    core,
    inputs: {},
  });

  assert.deepEqual(failures, []);
  assert.strictEqual(calls.pullGet, 1);
  assert.strictEqual(calls.issueGet, 0);
  assert.strictEqual(calls.pullUpdate, 0);
  assert.match(messages.join('\n'), /release-please PR/);
});

test('run leaves source repair warning unresolved when issue fetch fails', async () => {
  const calls = {
    listComments: 0,
    updateComment: 0,
  };
  const github = {
    paginate: async () => {
      calls.listComments += 1;
      return [{ id: 99, body: '<!-- missing-issue-warning -->\nstale warning' }];
    },
    rest: {
      pulls: {
        get: async () => ({
          data: {
            number: 55,
            state: 'open',
            title: 'Sync body',
            body: 'Refs #123',
            head: { sha: 'abc123', ref: 'codex/sync-body' },
            labels: [],
          },
        }),
        update: async () => {
          throw new Error('should not update PR body');
        },
      },
      issues: {
        get: async () => {
          throw new Error('issue not found');
        },
        listComments: {},
        updateComment: async () => {
          calls.updateComment += 1;
        },
      },
    },
  };
  const failures = [];
  const core = {
    info: () => {},
    debug: () => {},
    warning: () => {},
    error: () => {},
    setFailed: (message) => failures.push(message),
  };

  await run({
    github,
    context: {
      repo: { owner: 'octo', repo: 'demo' },
      eventName: 'pull_request',
      payload: {
        pull_request: {
          number: 55,
          head: { sha: 'abc123' },
        },
      },
    },
    core,
    inputs: {},
  });

  assert.strictEqual(calls.listComments, 0);
  assert.strictEqual(calls.updateComment, 0);
  assert.match(failures[0], /issue not found/);
});

// ========== fetchConnectorCheckboxStates tests ==========

test('fetchConnectorCheckboxStates extracts checked boxes from connector bot comments', async () => {
  const mockGithub = {
    paginate: async (method, params) => {
      assert.strictEqual(params.issue_number, 123);
      return [
        {
          user: { login: 'chatgpt-codex-connector[bot]' },
          body: `
## Work Summary

- [x] Implemented feature A
- [ ] Feature B pending
- [x] Added tests for feature A
          `.trim(),
        },
      ];
    },
    rest: {
      issues: {
        listComments: {},
      },
    },
  };

  const states = await fetchConnectorCheckboxStates(mockGithub, 'owner', 'repo', 123, null);

  assert.strictEqual(states.size, 2);
  assert.strictEqual(states.get('implemented feature a'), true);
  assert.strictEqual(states.get('added tests for feature a'), true);
  assert.strictEqual(states.has('feature b pending'), false);
});

test('fetchConnectorCheckboxStates ignores non-connector comments', async () => {
  const mockGithub = {
    paginate: async () => [
      {
        user: { login: 'regular-user' },
        body: '- [x] User checked something',
      },
      {
        user: { login: 'chatgpt-codex-connector[bot]' },
        body: '- [x] Connector checked this',
      },
    ],
    rest: { issues: { listComments: {} } },
  };

  const states = await fetchConnectorCheckboxStates(mockGithub, 'owner', 'repo', 1, null);

  assert.strictEqual(states.size, 1);
  assert.strictEqual(states.get('connector checked this'), true);
  assert.strictEqual(states.has('user checked something'), false);
});

test('fetchConnectorCheckboxStates returns empty map when no connector comments exist', async () => {
  const mockGithub = {
    paginate: async () => [
      { user: { login: 'user1' }, body: '- [x] Task done' },
      { user: { login: 'user2' }, body: 'LGTM!' },
    ],
    rest: { issues: { listComments: {} } },
  };

  const states = await fetchConnectorCheckboxStates(mockGithub, 'owner', 'repo', 1, null);

  assert.strictEqual(states.size, 0);
});

test('fetchConnectorCheckboxStates aggregates checked boxes from multiple connector comments', async () => {
  const mockGithub = {
    paginate: async () => [
      {
        user: { login: 'chatgpt-codex-connector[bot]' },
        body: '- [x] Task A completed',
      },
      {
        user: { login: 'github-actions[bot]' },
        body: '- [x] Task B done\n- [x] Task C done',
      },
      {
        user: { login: 'chatgpt-codex-connector[bot]' },
        body: '- [x] Task D finished',
      },
    ],
    rest: { issues: { listComments: {} } },
  };

  const states = await fetchConnectorCheckboxStates(mockGithub, 'owner', 'repo', 1, null);

  assert.strictEqual(states.size, 4);
  assert.strictEqual(states.get('task a completed'), true);
  assert.strictEqual(states.get('task b done'), true);
  assert.strictEqual(states.get('task c done'), true);
  assert.strictEqual(states.get('task d finished'), true);
});

test('fetchConnectorCheckboxStates handles API errors gracefully', async () => {
  const mockGithub = {
    paginate: async () => {
      throw new Error('API rate limit exceeded');
    },
    rest: { issues: { listComments: {} } },
  };

  const mockCore = {
    warning: () => {},
    info: () => {},
  };

  const states = await fetchConnectorCheckboxStates(mockGithub, 'owner', 'repo', 1, mockCore);

  assert.strictEqual(states.size, 0);
});

test('fetchConnectorCheckboxStates handles comments with null user', async () => {
  const mockGithub = {
    paginate: async () => [
      { user: null, body: '- [x] Orphaned comment' },
      { user: { login: 'chatgpt-codex-connector[bot]' }, body: '- [x] Valid task' },
    ],
    rest: { issues: { listComments: {} } },
  };

  const states = await fetchConnectorCheckboxStates(mockGithub, 'owner', 'repo', 1, null);

  assert.strictEqual(states.size, 1);
  assert.strictEqual(states.get('valid task'), true);
});

test('findUnauthorizedCompletionAuthors detects completion checkpoint authors', () => {
  const comments = [
    {
      user: { login: 'custom-bot[bot]' },
      body: '<!-- codex-completion-checkpoint -->\n- [x] Done',
    },
    {
      user: { login: 'github-actions[bot]' },
      body: '<!-- codex-completion-checkpoint -->\n- [x] Done',
    },
  ];

  const result = findUnauthorizedCompletionAuthors(comments);

  assert.deepStrictEqual(result, ['custom-bot[bot]']);
});

test('buildCompletionAuthorWarningBody includes marker and logins', () => {
  const body = buildCompletionAuthorWarningBody(['custom-bot[bot]']);

  assert.ok(body.includes('<!-- completion-author-warning -->'));
  assert.ok(body.includes('custom-bot[bot]'));
});

test('upsertCompletionAuthorWarning creates comment for unauthorized authors', async () => {
  const calls = { create: 0, update: 0, lastBody: '' };
  const github = {
    rest: {
      issues: {
        createComment: async ({ body }) => {
          calls.create += 1;
          calls.lastBody = body;
        },
        updateComment: async () => {
          calls.update += 1;
        },
      },
    },
  };

  await upsertCompletionAuthorWarning({
    github,
    owner: 'octo',
    repo: 'demo',
    prNumber: 42,
    comments: [],
    unauthorizedLogins: ['custom-bot[bot]'],
    core: { info: () => {}, warning: () => {} },
  });

  assert.strictEqual(calls.create, 1);
  assert.strictEqual(calls.update, 0);
  assert.ok(calls.lastBody.includes('custom-bot[bot]'));
});

test('upsertCompletionAuthorWarning resolves existing warning comment', async () => {
  const calls = { create: 0, update: 0, lastBody: '' };
  const github = {
    rest: {
      issues: {
        createComment: async () => {
          calls.create += 1;
        },
        updateComment: async ({ body }) => {
          calls.update += 1;
          calls.lastBody = body;
        },
      },
    },
  };

  await upsertCompletionAuthorWarning({
    github,
    owner: 'octo',
    repo: 'demo',
    prNumber: 42,
    comments: [{ id: 99, body: '<!-- completion-author-warning -->' }],
    unauthorizedLogins: [],
    core: { info: () => {}, warning: () => {} },
  });

  assert.strictEqual(calls.create, 0);
  assert.strictEqual(calls.update, 1);
  assert.ok(calls.lastBody.includes('Completion Comment Authors Authorized'));
});

test('resolveAgentType prefers explicit inputs over labels', () => {
  const agentType = resolveAgentType({
    inputs: { agent_type: 'codex' },
    env: { AGENT_TYPE: 'claude' },
    pr: { labels: [{ name: 'agent:gemini' }] },
  });

  assert.strictEqual(agentType, 'codex');
});

test('resolveAgentType falls back to agent label when inputs are missing', () => {
  const agentType = resolveAgentType({
    inputs: {},
    env: {},
    pr: { labels: [{ name: 'priority:high' }, { name: 'agent:codex' }] },
  });

  assert.strictEqual(agentType, 'codex');
});

test('resolveAgentType returns empty string when no agent source is available', () => {
  const agentType = resolveAgentType({
    inputs: {},
    env: {},
    pr: { labels: [{ name: 'needs-human' }] },
  });

  assert.strictEqual(agentType, '');
});

test('buildStatusBlock preserves numbered completion through normalization and repeated refresh', () => {
  for (const [name, build] of [
    ['source', buildStatusBlock],
    ['template', templateBuildStatusBlock],
  ]) {
    let existingBody = [
      '1. [x] Pending task',
      '<!-- auto-status-summary:start -->',
      '#### Tasks',
      '7)\t[X] Finished task',
      '8) [ ] Pending task',
      '```markdown',
      '9) [x] Pending task',
      '```',
      '#### Acceptance criteria',
      '3.  [x] Validated outcome',
      '4. [ ] Pending outcome',
      '<!-- auto-status-summary:end -->',
    ].join('\n');

    for (const number of [12, 20]) {
      const output = build({
        scope: 'Preserve numbered checklist state',
        tasks: `${number})  [ ] Finished task\n${number + 1}) [ ] Pending task`,
        acceptance: '2.\t[ ] Validated outcome\n3. [ ] Pending outcome',
        existingBody,
        connectorStates: new Map(),
        workflowRuns: new Map(),
        requiredChecks: [],
        agentType: 'codex',
      });
      assert.ok(output.includes([
        '#### Tasks',
        `${number}) [x] Finished task`,
        `${number + 1}) [ ] Pending task`,
      ].join('\n')), `${name}: renumbered tasks retain only actual completion`);
      assert.ok(output.includes([
        '#### Acceptance criteria',
        '2. [x] Validated outcome',
        '3. [ ] Pending outcome',
      ].join('\n')), `${name}: acceptance state survives whitespace normalization`);
      existingBody = output;
    }
  }
});

test('buildStatusBlock hides workflow details for CLI agents', () => {
  const workflowRuns = new Map([
    ['gate', {
      name: 'Gate',
      created_at: '2024-01-02T00:00:00Z',
      status: 'completed',
      conclusion: 'success',
      html_url: 'https://example.com/run',
    }],
  ]);

  const output = buildStatusBlock({
    scope: '- [ ] Scope item',
    tasks: '- [ ] Task item',
    acceptance: '- [ ] Acceptance item',
    headSha: 'abc123',
    workflowRuns,
    requiredChecks: ['gate'],
    existingBody: '',
    connectorStates: new Map(),
    core: null,
    agentType: 'codex',
  });

  assert.ok(output.includes('## Automated Status Summary'));
  assert.ok(output.includes('#### Scope'));
  assert.ok(output.includes('#### Tasks'));
  assert.ok(output.includes('#### Acceptance criteria'));
  assert.ok(!output.includes('**Head SHA:**'));
  assert.ok(!output.includes('**Latest Runs:**'));
  assert.ok(!output.includes('**Required:**'));
  assert.ok(!output.includes('| Workflow / Job |'));
});

test('buildStatusBlock includes workflow details for non-CLI agents', () => {
  const workflowRuns = new Map([
    ['gate', {
      name: 'Gate',
      created_at: '2024-01-02T00:00:00Z',
      status: 'completed',
      conclusion: 'success',
      html_url: 'https://example.com/run',
    }],
  ]);

  const output = buildStatusBlock({
    scope: '- [ ] Scope item',
    tasks: '- [ ] Task item',
    acceptance: '- [ ] Acceptance item',
    headSha: 'abc123',
    workflowRuns,
    requiredChecks: ['gate'],
    existingBody: '',
    connectorStates: new Map(),
    core: null,
    agentType: '',
    owner: 'octo',
    repo: 'demo',
  });

  assert.ok(output.includes('**Head SHA:** abc123'));
  assert.ok(output.includes('**Required:** gate: ✅ success'));
  assert.ok(output.includes('| Workflow / Job |'));
});

test('buildStatusBlock omits PR meta manager self status', () => {
  const workflowRuns = new Map([
    ['agents pr meta manager', {
      name: 'Agents PR meta manager',
      created_at: '2024-01-03T00:00:00Z',
      status: 'in_progress',
      conclusion: null,
      html_url: 'https://example.com/meta-run',
    }],
    ['gate', {
      name: 'Gate',
      created_at: '2024-01-02T00:00:00Z',
      status: 'completed',
      conclusion: 'success',
      html_url: 'https://example.com/gate-run',
    }],
  ]);

  const output = buildStatusBlock({
    scope: '- [ ] Scope item',
    tasks: '- [ ] Task item',
    acceptance: '- [ ] Acceptance item',
    headSha: 'abc123',
    workflowRuns,
    requiredChecks: ['gate'],
    existingBody: '',
    connectorStates: new Map(),
    core: null,
    agentType: '',
    owner: 'octo',
    repo: 'demo',
  });

  assert.ok(output.includes('**Latest Runs:** ✅ success — Gate'));
  assert.ok(output.includes('| Gate | ✅ success | [View run](https://example.com/gate-run) |'));
  assert.ok(!output.includes('Agents PR meta manager'));
  assert.ok(!output.includes('https://example.com/meta-run'));
});

test('buildStatusBlock inserts context between scope and tasks', () => {
  const result = buildStatusBlock({
    scope: 'Scope text',
    contextSection: '## Context for Agent\n- Related #123',
    tasks: '- [ ] Task one',
    acceptance: '- [ ] Done',
    headSha: 'abc123',
    workflowRuns: new Map(),
    requiredChecks: [],
    existingBody: '',
    connectorStates: new Map(),
    core: null,
    agentType: 'codex',
    owner: 'octo',
    repo: 'demo',
  });

  const scopeIndex = result.indexOf('#### Scope');
  const contextIndex = result.indexOf('<!-- Updated WORKFLOW_OUTPUTS.md context:start -->');
  const tasksIndex = result.indexOf('#### Tasks');

  assert.ok(scopeIndex !== -1, 'scope header missing');
  assert.ok(contextIndex !== -1, 'context markers missing');
  assert.ok(tasksIndex !== -1, 'tasks header missing');
  assert.ok(scopeIndex < contextIndex, 'context should appear after scope');
  assert.ok(contextIndex < tasksIndex, 'context should appear before tasks');
  assert.ok(result.includes('## Context for Agent'));
});

test('buildStatusBlock omits context markers when empty', () => {
  const result = buildStatusBlock({
    scope: 'Scope text',
    contextSection: '',
    tasks: '- [ ] Task one',
    acceptance: '- [ ] Done',
    headSha: 'abc123',
    workflowRuns: new Map(),
    requiredChecks: [],
    existingBody: '',
    connectorStates: new Map(),
    core: null,
    agentType: 'codex',
    owner: 'octo',
    repo: 'demo',
  });

  assert.ok(!result.includes('<!-- Updated WORKFLOW_OUTPUTS.md context:start -->'));
  assert.ok(!result.includes('<!-- Updated WORKFLOW_OUTPUTS.md context:end -->'));
});

test('buildStatusBlock linkifies related issue references in context', () => {
  const result = buildStatusBlock({
    scope: 'Scope text',
    contextSection: '## Context for Agent\n### Related Issues/PRs\n- #123\n- octo/demo#456',
    tasks: '- [ ] Task one',
    acceptance: '- [ ] Done',
    headSha: 'abc123',
    workflowRuns: new Map(),
    requiredChecks: [],
    existingBody: '',
    connectorStates: new Map(),
    core: null,
    agentType: 'codex',
    owner: 'octo',
    repo: 'demo',
  });

  assert.ok(result.includes('[#123](https://github.com/octo/demo/issues/123)'));
  assert.ok(result.includes('[octo/demo#456](https://github.com/octo/demo/issues/456)'));
});

test('extractIssueRefsFromText normalizes GitHub issue and pull URLs', () => {
  const refs = extractIssueRefsFromText(
    'See https://github.com/octo/demo/issues/12 and https://github.com/octo/demo/pull/34.'
  );

  assert.deepStrictEqual(refs, ['octo/demo#12', 'octo/demo#34']);
});

test('augmentContextWithRelatedIssues appends related refs when missing section', () => {
  const contextSection = '## Context for Agent\n### Design Decisions\n- Keep behavior stable.';
  const issueBody = 'Related to #123 and octo/demo#456 for background.';

  const augmented = augmentContextWithRelatedIssues(contextSection, issueBody);
  const result = buildStatusBlock({
    scope: 'Scope text',
    contextSection: augmented,
    tasks: '- [ ] Task one',
    acceptance: '- [ ] Done',
    headSha: 'abc123',
    workflowRuns: new Map(),
    requiredChecks: [],
    existingBody: '',
    connectorStates: new Map(),
    core: null,
    agentType: 'codex',
    owner: 'octo',
    repo: 'demo',
  });

  assert.ok(result.includes('### Related Issues/PRs'));
  assert.ok(result.includes('[#123](https://github.com/octo/demo/issues/123)'));
  assert.ok(result.includes('[octo/demo#456](https://github.com/octo/demo/issues/456)'));
});

test('augmentContextWithRelatedIssues adds missing refs to existing section', () => {
  const contextSection = [
    '## Context for Agent',
    '### Related Issues/PRs',
    '- #123',
    '### References',
    '- https://example.com',
  ].join('\n');
  const issueBody = 'Follow-up in #124 and octo/demo#456.';

  const augmented = augmentContextWithRelatedIssues(contextSection, issueBody);

  assert.ok(augmented.includes('- #123'));
  assert.ok(augmented.includes('- #124'));
  assert.ok(augmented.includes('- octo/demo#456'));
  assert.strictEqual(augmented.match(/### Related Issues\/PRs/g).length, 1);
});

// ========== upsertBlock tests ==========

test('upsertBlock replaces content between existing markers', () => {
  const body = `Preamble text

<!-- my-block:start -->
Old content here
<!-- my-block:end -->

Footer text`;

  const result = upsertBlock(body, 'my-block', '<!-- my-block:start -->\nNew content\n<!-- my-block:end -->');

  assert.ok(result.includes('New content'));
  assert.ok(!result.includes('Old content'));
  assert.ok(result.includes('Preamble text'));
  assert.ok(result.includes('Footer text'));
});

test('upsertBlock appends when no markers exist', () => {
  const body = 'Just a PR body with no markers';

  const result = upsertBlock(body, 'my-block', '<!-- my-block:start -->\nNew block\n<!-- my-block:end -->');

  assert.ok(result.startsWith('Just a PR body'));
  assert.ok(result.includes('New block'));
});

test('upsertBlock appends to empty body', () => {
  const result = upsertBlock('', 'my-block', '<!-- my-block:start -->\nContent\n<!-- my-block:end -->');

  assert.ok(result.includes('Content'));
  assert.ok(!result.startsWith('\n'));
});

test('upsertBlock removes duplicate marker pairs from race conditions', () => {
  const body = `Preamble

<!-- status:start -->
First copy (stale)
<!-- status:end -->

Middle content

<!-- status:start -->
Second copy (also stale)
<!-- status:end -->

Footer`;

  const replacement = '<!-- status:start -->\nFresh content\n<!-- status:end -->';
  const result = upsertBlock(body, 'status', replacement);

  // Should contain exactly one pair of markers
  const startCount = (result.match(/<!-- status:start -->/g) || []).length;
  const endCount = (result.match(/<!-- status:end -->/g) || []).length;
  assert.strictEqual(startCount, 1, 'should have exactly one start marker');
  assert.strictEqual(endCount, 1, 'should have exactly one end marker');

  // Should contain the fresh content
  assert.ok(result.includes('Fresh content'));
  assert.ok(!result.includes('First copy'));
  assert.ok(!result.includes('Second copy'));

  // Should preserve surrounding content including text between duplicates
  assert.ok(result.includes('Preamble'));
  assert.ok(result.includes('Middle content'));
  assert.ok(result.includes('Footer'));
});

test('upsertBlock removes three duplicate marker pairs', () => {
  const body = [
    '<!-- b:start -->\nCopy 1\n<!-- b:end -->',
    '<!-- b:start -->\nCopy 2\n<!-- b:end -->',
    '<!-- b:start -->\nCopy 3\n<!-- b:end -->',
  ].join('\n\n');

  const result = upsertBlock(body, 'b', '<!-- b:start -->\nFinal\n<!-- b:end -->');

  const startCount = (result.match(/<!-- b:start -->/g) || []).length;
  assert.strictEqual(startCount, 1);
  assert.ok(result.includes('Final'));
  assert.ok(!result.includes('Copy 1'));
  assert.ok(!result.includes('Copy 2'));
  assert.ok(!result.includes('Copy 3'));
});

test('upsertBlock collapses excessive newlines after removing duplicates', () => {
  const body = `Before

<!-- s:start -->
Old
<!-- s:end -->



<!-- s:start -->
Dup
<!-- s:end -->

After`;

  const result = upsertBlock(body, 's', '<!-- s:start -->\nNew\n<!-- s:end -->');

  // No triple+ newlines should remain
  assert.ok(!result.match(/\n{3,}/), 'should not have triple+ newlines');
  assert.ok(result.includes('After'));
});

test('upsertBlock preserves triple newlines in single-pair case (no duplicates)', () => {
  const body = `Before\n\n\n<!-- m:start -->\nOld\n<!-- m:end -->\n\n\nAfter`;

  const result = upsertBlock(body, 'm', '<!-- m:start -->\nNew\n<!-- m:end -->');

  // Triple newlines outside the managed block should be preserved
  // when no duplicate removal occurred
  assert.ok(result.includes('Before'));
  assert.ok(result.includes('New'));
  assert.ok(result.includes('After'));
  assert.ok(result.includes('\n\n\n'), 'should preserve existing triple newlines when no duplicates removed');
});


test('metadata regeneration preserves outside task lines before and after the summary', () => {
  const before = '## Reviewer tasks\n- [ ] Exercise the error path\n  and retain its output.\n\n';
  const after = '\n\n## More acceptance\n- [ ] Verify the packaged command';
  const oldSummary = '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Source task\n<!-- auto-status-summary:end -->';
  const newSummary = '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Refreshed source task\n<!-- auto-status-summary:end -->';
  const preamble = '<!-- pr-preamble:start -->\nCloses #3441\n<!-- pr-preamble:end -->';
  const refresh = (body) => upsertBlock(upsertBlock(stripPrTemplateContent(body), 'pr-preamble', preamble), 'auto-status-summary', newSummary);
  const result = refresh(before + oldSummary + after);
  assert.ok(result.startsWith(before));
  assert.ok(result.includes(after));
  assert.ok(result.includes(newSummary));
  assert.equal(refresh(result), result);
});

for (const templatePath of ['../../../.github/PULL_REQUEST_TEMPLATE.md', '../../../templates/consumer-repo/.github/PULL_REQUEST_TEMPLATE.md']) {
  test(`metadata refresh removes template controls and retains genuine reviewer tasks (${templatePath})`, () => {
    const template = require('fs').readFileSync(require('path').resolve(__dirname, templatePath), 'utf8');
    const summary = '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Source task\n<!-- auto-status-summary:end -->';
    assert.equal(stripPrTemplateContent(template + summary), summary);
    const reviewer = '## Review tasks\n> - [ ] Check the error path\n>   and its diagnostic.\n';
    const cleaned = stripPrTemplateContent(template + reviewer + summary);
    assert.ok(cleaned.includes(reviewer));
    assert.doesNotMatch(cleaned, /\[[ xX]\] (?:GitHub issue|Direct PR|Verifier should|Keepalive may)/);
    assert.equal(stripPrTemplateContent(cleaned), cleaned);
    // A genuine task in Notes within Workflow Source must also survive.
    const notes = template.replace('Notes:', 'Notes:\n- [ ] Verify the provenance record');
    assert.match(stripPrTemplateContent(notes + summary), /- \[ \] Verify the provenance record/);
  });
}

for (const hidden of ['<!--\n- [ ] Hidden comment\n-->\n', '```markdown\n- [ ] Fenced example\n```\n', '> ```markdown\n> - [ ] Quoted fenced example\n> ```\n']) {
  test(`metadata refresh preserves non-template prefix with hidden checkbox: ${hidden.split('\n')[0]}`, () => {
    const summary = '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Source task\n<!-- auto-status-summary:end -->';
    const body = '## Stale template\n' + hidden + summary;
    assert.equal(stripPrTemplateContent(body), body);
  });
}

test('resolveNonIssueWorkflowSourceContextForBodySync keeps a declared workflow-source over relation wording', () => {
  for (const relation of [
    'left to issue #123',
    'keepalive on issue #123',
    'Related to #123',
    'Refs #123',
    'References issue #123',
    'source issue #123',
    'Issue #123',
    '> **Source:** Issue #123',
    '<!-- meta:related-issue:123 -->',
  ]) {
    const body = `<!-- workflow-source:local_request -->\n${relation}`;
    assert.equal(resolveNonIssueWorkflowSourceContextForBodySync({ body }, 123).sourceType, 'local_request');
    assert.equal(resolveNonIssueWorkflowSourceContextForBodySync({
      body: '<!-- workflow-source:local_request -->', title: relation,
    }, 123).sourceType, 'local_request');
    for (const intent of ['Closes #123', 'Fixes issue #123', 'Resolves #123', '<!-- meta:issue:123 -->']) {
      assert.equal(resolveNonIssueWorkflowSourceContextForBodySync({ body: `${body}\n${intent}` }, 123), null);
      assert.equal(resolveNonIssueWorkflowSourceContextForBodySync({ body, title: intent }, 123), null);
      assert.equal(resolveNonIssueWorkflowSourceContextForBodySync({
        body: `${body}\n${intent}`,
      }, 456).sourceType, 'local_request');
    }
  }
});

test('buildPreamble writes a non-closing link for a relation-derived source issue', () => {
  for (const sourceIssue of [undefined, { labels: [{ name: 'campaign:active' }] }]) {
    for (const via of ['mention', 'title']) {
      const body = buildPreamble({ issueNumber: 123, via, sourceIssue });
      assert.match(body, /Related to #123/);
      assert.match(body, /<!-- meta:related-issue:123 -->/);
      assert.match(body, /> \*\*Source:\*\* Issue #123/);
      assert.doesNotMatch(body, /Closes #123|<!-- meta:issue:123 -->/);
      assert.deepEqual([...extractClosingIssueNumbersFromText(body)], []);
      assert.deepEqual(extractIssueSourceFromPull({ body }), {
        issueNumber: 123, via: 'mention',
      });
    }
  }
  for (const via of ['meta', 'closing', 'branch']) {
    const body = buildPreamble({ issueNumber: 123, via });
    assert.match(body, /Closes #123/);
    assert.match(body, /<!-- meta:issue:123 -->/);
  }
});

test('consumer PR body sync scripts match their Workflows sources byte-for-byte', () => {
  for (const script of ['agents_pr_meta_update_body.js', 'issue_scope_parser.js', 'source_context.js']) {
    const source = path.resolve(__dirname, '..', script);
    const template = path.resolve(
      __dirname, '../../../templates/consumer-repo/.github/scripts', script,
    );
    assert.deepEqual(fs.readFileSync(template), fs.readFileSync(source), script);
  }
});

test('a relation-sourced PR stays non-closing across two body syncs', async (t) => {
  for (const [name, sync] of [['Workflows source', run], ['consumer template', templateRun]]) {
    await t.test(name, async (t) => {
      await t.test('body mention', () => assertIssueSyncPreservesIntent(sync));
      await t.test('body mention takes precedence over an issue branch', () => {
        return assertIssueSyncPreservesIntent(sync, {
          head: { sha: 'abc123', ref: 'codex/issue-123' },
        });
      });
      await t.test('related marker takes precedence over conflicting branch and title issues', () => {
        return assertIssueSyncPreservesIntent(sync, {
          body: '<!-- meta:related-issue:123 -->',
          head: { sha: 'abc123', ref: 'codex/issue-456' },
          title: 'Issue #789: repair a local request',
        });
      });
      await t.test('title reference', () => assertIssueSyncPreservesIntent(sync, {
        title: 'Issue #123: repair a local request', body: 'A local fix without an issue link',
      }));
    });
  }
});

test('explicit closing titles remain closing across two source and template body syncs', async () => {
  for (const sync of [run, templateRun]) {
    for (const title of ['Fixes #123', 'Closes issue #123', 'Resolves #123']) {
      await assertIssueSyncPreservesIntent(sync, { title, body: 'A local fix without an issue link' }, true);
      await assertIssueSyncPreservesIntent(sync, { title, body: 'Tests cover issue #456 behavior' }, true);
      await assertIssueSyncPreservesIntent(sync, { title, body: 'Refs #456 and issue #789' }, true);
      await assertIssueSyncPreservesIntent(sync, { title, body: '<!-- pr-preamble:start -->\n<!-- meta:related-issue:123 -->\nRelated to #123\n<!-- pr-preamble:end -->' }, true);
    }
  }
});

test('documented missing-source recovery preserves intent in source and consumer body syncs', async (t) => {
  const document = fs.readFileSync(
    path.resolve(__dirname, '../../../docs/keepalive/GoalsAndPlumbing.md'), 'utf8',
  );
  const recovery = document.match(/^- \*\*Missing Workflow Source:\*\*.*$/m);
  assert.ok(recovery, 'the operator guide must document missing-source recovery');

  for (const { instruction, marker, link, closing } of [
    {
      instruction: 'For a non-closing reference',
      marker: '<!-- meta:related-issue:<issue_number> -->',
      link: 'Related to #<issue_number>',
      closing: false,
    },
    {
      instruction: 'For explicit closing intent',
      marker: '<!-- meta:issue:<issue_number> -->',
      link: 'Closes #<issue_number>',
      closing: true,
    },
  ]) {
    const example = recovery[0].match(new RegExp(
      instruction + ', add a hidden `([^`]+)` marker plus a visible `([^`]+)` line\\.',
    ));
    assert.ok(example, `missing documented instructions: ${instruction}`);
    assert.equal(example[1], marker, `${instruction}: marker must express the intended linkage`);
    assert.equal(example[2], link, `${instruction}: visible link must agree with the marker`);
    const body = `${example[1]}\n${example[2]}`.replaceAll('<issue_number>', '123');

    for (const [name, sync] of [['Workflows source', run], ['consumer template', templateRun]]) {
      await t.test(`${name}: ${instruction}`, () => {
        return assertIssueSyncPreservesIntent(sync, { body }, closing);
      });
    }
  }
});

test('missing-source recovery preserves related and closing intent across two body syncs', async (t) => {
  for (const [name, sync] of [['Workflows source', run], ['consumer template', templateRun]]) {
    await t.test(name, async (t) => {
      await t.test('non-closing recovery', () => assertIssueSyncPreservesIntent(sync, {
        body: '<!-- meta:related-issue:123 -->\nRelated to #123',
      }));
      await t.test('explicit closing recovery', () => assertIssueSyncPreservesIntent(sync, {
        body: '<!-- meta:issue:123 -->\nCloses #123',
      }, true));
      await t.test('a closing marker overrides visible relation wording', () => {
        return assertIssueSyncPreservesIntent(sync, {
          body: '<!-- meta:issue:123 -->\nRelated to #123',
        }, true);
      });
    });
  }
});

test('closing-keyword and branch sources retain closing intent across two body syncs', async (t) => {
  for (const [name, sync] of [['Workflows source', run], ['consumer template', templateRun]]) {
    await t.test(name, async (t) => {
      for (const body of ['Closes #123', 'Fixes issue #123', 'Resolves #123']) {
        await t.test(body, () => assertIssueSyncPreservesIntent(sync, { body }, true));
      }
      await t.test('issue branch without a body or title reference', () => {
        return assertIssueSyncPreservesIntent(sync, {
          body: 'A local fix without an issue link',
          head: { sha: 'abc123', ref: 'codex/issue-123' },
        }, true);
      });
    });
  }
});

test('keepalive-gate-citation survives status refresh only for the current acceptance plan', async (t) => {
  // Runs scripts/runner_lib/acceptance_gate.py beside the module; the consumer copy of this
  // byte-identical module has no template copy of that script since cohesion C1.
  for (const [name, sync] of [['Workflows source', run]]) {
    await t.test(name, () => assertGateCitationRefresh(sync));
  }
});

async function assertGateCitationRefresh(sync) {
  const { acceptanceGatePlan, renderDeterministicGates } = require('../keepalive_loop');
  const { formatStateComment } = require('../keepalive_state');
  const context = { repo: { owner: 'octo', repo: 'demo' }, eventName: 'pull_request',
    payload: { pull_request: { number: 55, head: { sha: 'abc123' } } } };
  const pull = {
    number: 55, state: 'open', title: 'Repair a local request',
    body: '<!-- meta:issue:123 -->\nCloses #123',
    head: { sha: 'abc123', ref: 'feature/gate-report' }, base: { ref: 'main' }, labels: [],
  };
  let issueBody = '## Tasks\n- [x] Ship the fix\n\n## Acceptance Criteria\n- [x] `node --test gate.test.js` passes';
  let comments = [];
  let pullReads = 0;
  let issueReads = 0;
  let simulatePush = false;
  const failures = [];
  const github = {
    paginate: async () => comments,
    graphql: async () => ({ repository: { ref: { branchProtectionRule: null } } }),
    rest: {
      pulls: {
        get: async () => {
          pullReads++;
          if (simulatePush && pullReads === 2) {
            pull.head.sha = 'new-head';
            pull.body = 'Body for the new head';
          }
          return { data: { ...pull, head: { ...pull.head } } };
        },
        update: async ({ body }) => { pull.body = body; },
      },
      issues: {
        get: async () => {
          issueReads++;
          return { data: { body: issueBody, labels: [] } };
        },
        listComments: async () => ({ data: comments }),
      },
      actions: {
        listWorkflowRunsForRepo: async () => ({ data: { workflow_runs: [] } }),
        listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      },
    },
  };
  const core = { info() {}, debug() {}, warning() {}, error() {}, setFailed(message) { failures.push(message); } };
  const args = { github, core, inputs: {}, context };
  await sync(args);
  const gates = await acceptanceGatePlan({ github, context, pr: pull });
  gates.results = [{ ...gates.commands[0], exit_code: 0 }];
  pull.body = renderDeterministicGates(pull.body, gates);
  comments = [{
    user: { login: 'stranske-keepalive[bot]', type: 'Bot' },
    body: formatStateComment({ pr_number: pull.number, deterministic_gates: gates }),
  }];
  issueReads = 0;
  await sync(args);
  assert.match(pull.body, /^Deterministic gates: 1\/1 passed\nCriterion 1: PASS — `node --test gate.test.js` \(exit 0\)/m);
  assert.equal(issueReads, 1, 'the report and status must use one issue snapshot');
  const bodyWithReport = pull.body;
  await sync(args);
  assert.equal(pull.body, bodyWithReport, 'repeated refreshes must preserve exactly one report');
  const currentIssueBody = issueBody;
  for (const [before, after] of [
    ['Ship the fix', 'Ship the fix and verify deployment'],
    ['`node --test gate.test.js` passes', '`node --test gate.test.js` passes without retries'],
  ]) {
    issueBody = currentIssueBody.replace(before, after);
    pull.body = bodyWithReport;
    await sync(args);
    assert.doesNotMatch(pull.body, /^Deterministic gates:/m,
      'changed source requirements must invalidate results even when the command is unchanged');
    assert.ok(pull.body.includes(after), 'the refreshed status must contain the new requirement');
  }
  issueBody = currentIssueBody;
  const trustedComment = comments[0];
  comments = [trustedComment, {
    user: { login: 'untrusted', type: 'User' },
    body: formatStateComment({
      pr_number: pull.number,
      deterministic_gates: { ...gates, results: [{ ...gates.commands[0], exit_code: 1 }] },
    }),
  }];
  pull.body = bodyWithReport;
  await sync(args);
  assert.equal(pull.body, bodyWithReport, 'a newer untrusted comment cannot override trusted results');
  comments = [trustedComment];
  issueBody = issueBody.replace('gate.test.js', 'different.test.js');
  await sync(args);
  assert.doesNotMatch(pull.body, /^Deterministic gates:/m);
  issueBody = issueBody.replace('different.test.js', 'gate.test.js');
  pull.body = bodyWithReport;
  pull.head.sha = context.payload.pull_request.head.sha = 'different-head';
  await sync(args);
  assert.doesNotMatch(pull.body, /^Deterministic gates:/m);
  pull.head.sha = context.payload.pull_request.head.sha = 'abc123';
  pull.body = bodyWithReport;
  comments[0].user = { login: 'untrusted', type: 'User' };
  await sync(args);
  assert.doesNotMatch(pull.body, /^Deterministic gates:/m);
  comments[0].user = { login: 'stranske-keepalive[bot]', type: 'Bot' };
  pull.body = bodyWithReport;
  pullReads = 0;
  simulatePush = true;
  await sync(args);
  assert.equal(pull.body, 'Body for the new head');
  assert.deepEqual(failures, []);
}

test('keepalive-gate-citation extractor is included in the reusable metadata checkout', () => {
  const workflow = fs.readFileSync(path.join(
    __dirname, '../../workflows/reusable-20-pr-meta.yml',
  ), 'utf8');
  const bodyUpdateJob = workflow.split('\n  pr_body_update:\n')[1]?.split(/\n {2}\w+:/)[0];
  assert.match(bodyUpdateJob, /^          sparse-checkout: \|\n(?: {12}[^\n]+\n)* {12}scripts\/runner_lib\/acceptance_gate\.py$/m);
});

test('consumer PR metadata admits explicit live manual dispatch and preserves other routes', () => {
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/reusable-20-pr-meta.yml'), 'utf8');
  const guard = (jobName) => {
    const job = workflow.split(`\n  ${jobName}:\n`)[1]?.split(/\n {2}\w+:/)[0];
    const match = job?.match(/^    if: (?:>-\n((?: {6}[^\n]*\n)+)|([^\n]+))/m);
    assert.ok(match, `Missing ${jobName} job guard`);
    return new Function('inputs', 'github', `return (${match[1] || match[2]})`);
  };
  const metadata = guard('pr_body_update');
  // Cohesion round 2 (D2): the consumer keepalive comment lane sent a repository_dispatch no
  // consumer listens for, so its jobs are gone and no consumer path can send it.
  for (const removed of ['keepalive_dispatch', 'keepalive_orchestrator', 'keepalive_from_gate']) {
    assert.equal(workflow.includes(`\n  ${removed}:\n`), false, `${removed} must stay removed`);
  }
  assert.equal(workflow.includes('runKeepaliveOrchestrator'), false);

  const dispatch = { event_name: 'workflow_dispatch', event_action: 'workflow_dispatch', dry_run: false };
  const event = { event_name: 'workflow_dispatch', event: { inputs: { handler: 'pr-meta', debug: 'false' } } };
  assert.equal(metadata(dispatch, event), true, 'Auto-Pilot PR metadata dispatch reaches the body writer');
  assert.equal(metadata({ ...dispatch, dry_run: true }, event), false, 'hub debug/preview blocks the body writer');
  for (const inputs of [{ handler: 'pr-meta', dry_run: 'true' }, { handler: 'bot-comments' }, { handler: '' }]) {
    assert.equal(metadata(dispatch, { ...event, event: { inputs } }), false);
  }
  assert.equal(metadata(dispatch, { event_name: 'pull_request' }), false);

  const pr = { event_name: 'pull_request', event_action: 'opened' };
  const issueComment = { event_name: 'issue_comment', event_action: 'created' };
  const gate = { event_name: 'workflow_run', event_action: 'success' };
  assert.equal(metadata(pr, {}), true);
  assert.equal(metadata(issueComment, {}), false);
  assert.equal(metadata(gate, {}), false);
});

test('manual consumer PR metadata renders the existing issue-backed body', async () => {
  await assertIssueSyncPreservesIntent((args) => run({
    ...args,
    context: { ...args.context, eventName: 'workflow_dispatch', payload: {} },
    inputs: { pr_number: '55' },
  }));
});

test('manual consumer PR metadata skips a closed PR and reports a missing PR without writing', async () => {
  for (const missing of [false, true]) {
    const failures = [];
    let lookups = 0;
    await run({
      github: { rest: { pulls: {
        get: async ({ pull_number }) => {
          assert.equal(pull_number, 55);
          lookups++;
          if (missing) {
            throw Object.assign(new Error('Not Found'), { status: 404 });
          }
          return { data: { number: 55, state: 'closed', head: { sha: 'abc123' } } };
        },
      } } },
      context: { repo: { owner: 'octo', repo: 'demo' }, eventName: 'workflow_dispatch' },
      inputs: { pr_number: '55' },
      core: { info() {}, warning() {}, error() {}, setFailed: (error) => failures.push(error) },
    });
    assert.equal(lookups, missing ? 1 : 2);
    assert.deepEqual(failures, missing ? ['PR Meta update failed: Not Found'] : []);
  }
});

async function assertIssueSyncPreservesIntent(sync, overrides = {}, closing = false) {
  const pull = {
    number: 55, state: 'open', title: 'Repair a local request',
    body: 'left to issue #123', head: { sha: 'abc123', ref: 'feature/relation' },
    base: { ref: 'main' }, labels: [],
    ...overrides,
  };
  const bodies = [];
  const fetchedIssues = [];
  let issueBody = '## Scope\nA local fix\n\n## Tasks\n- [ ] Fix the named behavior\n\n## Acceptance Criteria\n- [ ] Named regression passes';
  const failures = [];
  const github = {
    paginate: async () => [],
    graphql: async () => ({
      repository: { ref: { branchProtectionRule: null } },
    }),
    rest: {
      pulls: {
        get: async () => ({ data: { ...pull } }),
        update: async ({ body }) => { pull.body = body; bodies.push(body); },
      },
      issues: {
        get: async ({ issue_number }) => {
          fetchedIssues.push(issue_number);
          return { data: { body: issueBody, labels: [] } };
        },
        listComments: async () => ({ data: [] }),
      },
      actions: {
        listWorkflowRunsForRepo: async () => ({ data: { workflow_runs: [] } }),
        listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      },
    },
  };
  const core = { info() {}, debug() {}, warning() {}, error() {}, setFailed(message) { failures.push(message); } };
  const args = { github, core, inputs: {}, context: { repo: { owner: 'octo', repo: 'demo' }, eventName: 'pull_request', payload: { pull_request: { number: 55, head: { sha: 'abc123' } } } } };
  await sync(args);
  const firstBody = pull.body;
  issueBody = issueBody.replace('A local fix', 'Updated issue scope for the second sync');
  await sync(args);
  assert.deepEqual(failures, []);
  assert.deepEqual(fetchedIssues, [123, 123], 'both runs must fetch the same source issue');
  assert.equal(bodies.length, 2, 'both runs must write synchronized issue content');
  assert.notEqual(firstBody, pull.body);
  assert.match(pull.body, /Updated issue scope for the second sync/);
  for (const body of [firstBody, pull.body]) {
    if (closing) {
      assert.match(body, /<!-- meta:issue:123 -->/);
      assert.match(body, /Closes #123/);
      assert.doesNotMatch(body, /<!-- meta:related-issue:123 -->/);
      assert.doesNotMatch(extractBlock(body, 'pr-preamble'), /Related to #123/);
    } else {
      assert.match(body, /<!-- meta:related-issue:123 -->/);
      assert.match(body, /Related to #123/);
      assert.doesNotMatch(body, /Closes #123|<!-- meta:issue:123 -->/);
    }
    assert.deepEqual([...extractClosingIssueNumbersFromText(body)], closing ? [123] : []);
    assert.deepEqual(extractIssueSourceFromPull({ ...pull, body }), {
      issueNumber: 123, via: closing ? 'meta' : 'mention',
    });
  }
  return bodies;
}

// Orchestrator#1709 (2026-12-12): a PR whose preamble names ITSELF as the source issue
// (`<!-- meta:issue:N -->` with N = the PR number) made the writer read its own status block back
// as the issue: Scope, Tasks and "Context for Agent" came from the previous run's output, so each
// sync nested one more context block (215 copies, a 258 KB body, and the Gate's node step failed
// with E2BIG). Generated blocks are never source material.
test('a PR that is its own source issue keeps one context block across repeated syncs', async () => {
  const pull = {
    number: 55, state: 'open', title: 'Self-sourced PR',
    body: [
      '## Why',
      'A local change described in its own PR.',
      '',
      '## Scope',
      'Only the transport.',
      '',
      '## Context for Agent',
      '- See #12 for the earlier attempt.',
      '',
      '<!-- pr-preamble:start -->',
      '<!-- meta:issue:55 -->',
      'Closes #55',
      '<!-- pr-preamble:end -->',
    ].join('\n'),
    head: { sha: 'abc123', ref: 'feature/self' }, base: { ref: 'main' }, labels: [],
  };
  const failures = [];
  const github = {
    paginate: async () => [],
    graphql: async () => ({ repository: { ref: { branchProtectionRule: null } } }),
    rest: {
      pulls: {
        get: async () => ({ data: { ...pull } }),
        update: async ({ body }) => { pull.body = body; },
      },
      issues: {
        // GitHub serves a PR through the issues API: the "issue" IS the current PR body.
        get: async () => ({ data: { body: pull.body, labels: [] } }),
        listComments: async () => ({ data: [] }),
      },
      actions: {
        listWorkflowRunsForRepo: async () => ({ data: { workflow_runs: [] } }),
        listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      },
    },
  };
  const core = { info() {}, debug() {}, warning() {}, error() {}, setFailed(message) { failures.push(message); } };
  const args = { github, core, inputs: {}, context: { repo: { owner: 'octo', repo: 'demo' }, eventName: 'pull_request', payload: { pull_request: { number: 55, head: { sha: 'abc123' } } } } };
  const lengths = [];
  for (let i = 0; i < 5; i += 1) {
    await run(args);
    lengths.push(pull.body.length);
  }
  assert.deepEqual(failures, []);
  const blocks = pull.body.split('<!-- Updated WORKFLOW_OUTPUTS.md context:start -->').length - 1;
  assert.equal(blocks, 1, `context blocks after 5 syncs: ${blocks}`);
  assert.equal(new Set(lengths.slice(1)).size, 1, `body length must settle after one sync: ${lengths}`);
  assert.equal((pull.body.match(/<!-- auto-status-summary:start -->/g) || []).length, 1);
  assert.match(pull.body, /Only the transport\./);
});

test('stripGeneratedBlocks removes nested, repeated and unterminated generated blocks', () => {
  const ctx = (n) => `<!-- Updated WORKFLOW_OUTPUTS.md context:start -->\n## Context for Agent\n- ref ${n}\n<!-- Updated WORKFLOW_OUTPUTS.md context:end -->`;
  const body = [
    '## Scope', 'Keep me.', '',
    '<!-- auto-status-summary:start -->', '#### Scope', 'old', ctx(1), ctx(2), '<!-- auto-status-summary:end -->',
    ctx(3), '',
    '<!-- pr-preamble:start -->', 'Closes #55', '<!-- pr-preamble:end -->',
    '## Tasks', '- [ ] real task', '',
    '<!-- auto-status-summary:start -->', 'unterminated tail',
  ].join('\n');
  const out = stripGeneratedBlocks(body);
  assert.equal(out, '## Scope\nKeep me.\n\n## Tasks\n- [ ] real task');
  assert.equal(stripGeneratedBlocks(out), out, 'idempotent');
  assert.equal(stripGeneratedBlocks('## Scope\nNo generated blocks.'), '## Scope\nNo generated blocks.');
});

test('stripGeneratedBlocks matches the outer end marker of same-marker nesting', () => {
  const s = '<!-- auto-status-summary:start -->';
  const e = '<!-- auto-status-summary:end -->';
  const body = ['## Scope', 'Keep me.', s, 'outer head', s, 'inner', e, 'outer tail', e, '## Tasks', '- [ ] real task'].join('\n');
  const out = stripGeneratedBlocks(body);
  assert.equal(out, '## Scope\nKeep me.\n\n## Tasks\n- [ ] real task');
  assert.doesNotMatch(out, /outer tail|auto-status-summary/);
});

test('stripGeneratedBlocks keeps tasks after a quoted marker', () => {
  const tasks = '## Tasks\n- [ ] real task';
  const acceptance = '## Acceptance Criteria\n- [ ] real criterion';
  const trailer = [tasks, '', acceptance].join('\n');
  const markers = [
    'auto-status-summary',
    'pr-preamble',
    'Updated WORKFLOW_OUTPUTS.md context',
  ];
  for (const marker of markers) {
    const start = `<!-- ${marker}:start -->`;
    const inlineBody = [
      '## Scope',
      'Keep me.',
      `Docs cite ${start} on this line.`,
      trailer,
    ].join('\n');
    const fencedBody = [
      '## Scope',
      'Keep me.',
      '```',
      start,
      '```',
      trailer,
    ].join('\n');
    const backtickBody = [
      '## Scope',
      'Keep me.',
      `Docs cite \`${start}\` inline.`,
      trailer,
    ].join('\n');
    for (const body of [inlineBody, fencedBody, backtickBody]) {
      const out = stripGeneratedBlocks(body);
      assert.match(out, /## Tasks\n- \[ \] real task/, `marker ${marker}`);
      assert.match(out, /## Acceptance Criteria\n- \[ \] real criterion/, `marker ${marker}`);
      assert.match(out, /^## Scope\nKeep me\./m);
    }
  }
});

test('stripGeneratedBlocks ignores an unclosed fence inside a generated block', () => {
  const body = [
    '## Scope', 'Keep me.', '',
    '<!-- pr-preamble:start -->', '```', '<!-- pr-preamble:end -->', '',
    '<!-- auto-status-summary:start -->', 'generated', '<!-- auto-status-summary:end -->', '',
    '## Tasks', '- [ ] real task', '',
    '## Acceptance Criteria', '- [ ] real criterion',
  ].join('\n');
  const out = stripGeneratedBlocks(body);
  assert.equal(out, '## Scope\nKeep me.\n\n## Tasks\n- [ ] real task\n\n## Acceptance Criteria\n- [ ] real criterion');
  const sameMarker = [
    '## Scope', 'Keep me.', '',
    '<!-- auto-status-summary:start -->', '```', 'generated', '<!-- auto-status-summary:end -->', '',
    '## Tasks', '- [ ] real task',
  ].join('\n');
  assert.equal(stripGeneratedBlocks(sameMarker), '## Scope\nKeep me.\n\n## Tasks\n- [ ] real task');
});

test('stripGeneratedBlocks tracks fences in CRLF and mixed line endings', () => {
  for (const marker of ['auto-status-summary', 'pr-preamble', 'Updated WORKFLOW_OUTPUTS.md context']) {
    const crlf = [
      '## Scope', 'Keep me.', '```js', `<!-- ${marker}:start -->`, '```',
      '## Tasks', '- [ ] real task', '',
      '## Acceptance Criteria', '- [ ] real criterion',
    ].join('\r\n');
    const out = stripGeneratedBlocks(crlf);
    assert.match(out, /## Tasks\r\n- \[ \] real task/, `marker ${marker}`);
    assert.match(out, /## Acceptance Criteria\r\n- \[ \] real criterion/, `marker ${marker}`);
  }
  const mixed = '## Scope\r\nKeep me.\r\n```js\r\nexample\r\n```\n'
    + '<!-- auto-status-summary:start -->\ngenerated\n<!-- auto-status-summary:end -->\n'
    + '## Tasks\n- [ ] real task';
  const mixedOut = stripGeneratedBlocks(mixed);
  assert.doesNotMatch(mixedOut, /generated/);
  assert.match(mixedOut, /## Tasks\n- \[ \] real task/);
});

test('stripGeneratedBlocks does not open a fence on a standalone backtick span', () => {
  const body = [
    '## Scope', 'Keep me.', '```example```', '',
    '<!-- auto-status-summary:start -->', 'generated', '<!-- auto-status-summary:end -->', '',
    '## Tasks', '- [ ] real task',
  ].join('\n');
  assert.equal(stripGeneratedBlocks(body), '## Scope\nKeep me.\n```example```\n\n## Tasks\n- [ ] real task');
});

test('a self-sourced PR body that already holds duplicated context blocks collapses to one', async () => {
  const ctx = (n) => `<!-- Updated WORKFLOW_OUTPUTS.md context:start -->\n## Context for Agent\n\n### Related Issues/PRs\n- [#${n}](https://github.com/octo/demo/issues/${n})\n<!-- Updated WORKFLOW_OUTPUTS.md context:end -->`;
  const pull = {
    number: 56, state: 'open', title: 'Already duplicated',
    body: [
      '## Scope', 'Only the transport.', '',
      '<!-- pr-preamble:start -->', '<!-- meta:issue:56 -->', 'Closes #56', '<!-- pr-preamble:end -->', '',
      '<!-- auto-status-summary:start -->', '## Automated Status Summary', '#### Scope', 'Only the transport.', '',
      ...Array.from({ length: 12 }, (_, i) => ctx(i + 1)),
      '<!-- auto-status-summary:end -->',
    ].join('\n'),
    head: { sha: 'abc123', ref: 'feature/dup' }, base: { ref: 'main' }, labels: [],
  };
  const github = {
    paginate: async () => [],
    graphql: async () => ({ repository: { ref: { branchProtectionRule: null } } }),
    rest: {
      pulls: { get: async () => ({ data: { ...pull } }), update: async ({ body }) => { pull.body = body; } },
      issues: { get: async () => ({ data: { body: pull.body, labels: [] } }), listComments: async () => ({ data: [] }) },
      actions: {
        listWorkflowRunsForRepo: async () => ({ data: { workflow_runs: [] } }),
        listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      },
    },
  };
  const failures = [];
  const core = { info() {}, debug() {}, warning() {}, error() {}, setFailed(message) { failures.push(message); } };
  await run({ github, core, inputs: {}, context: { repo: { owner: 'octo', repo: 'demo' }, eventName: 'pull_request', payload: { pull_request: { number: 56, head: { sha: 'abc123' } } } } });
  assert.deepEqual(failures, []);
  assert.ok(pull.body.split('<!-- Updated WORKFLOW_OUTPUTS.md context:start -->').length - 1 <= 1);
  assert.doesNotMatch(pull.body, /\[#12\]/);
});
