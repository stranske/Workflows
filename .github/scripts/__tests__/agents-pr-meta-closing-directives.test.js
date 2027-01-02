'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const childProcess = require('node:child_process');

const { buildStatusBlock, neutralizeClosingDirectives, run } = require('../agents_pr_meta_update_body.js');

const HELD_TASK = 'If fewer than ten qualifying commits exist, leave A4 unchecked; do not close #6318.';
const ISSUE_BODY = [
  '## Why', 'Runtime proof is still missing.', '',
  '## Scope', 'Record the evidence.', '',
  '## Tasks', `- [ ] ${HELD_TASK}`, '',
  '## Acceptance Criteria', '- [ ] Evidence is recorded.',
].join('\n');

function statusBlock(overrides = {}) {
  return buildStatusBlock({
    scope: 'Scope text', contextSection: '', tasks: '- [ ] Task', acceptance: '- [ ] Done',
    headSha: 'abc123', workflowRuns: new Map(), requiredChecks: [], existingBody: '',
    connectorStates: new Map(), core: null, agentType: 'codex', owner: 'octo', repo: 'demo',
    ...overrides,
  });
}

async function syncTrackingPr(t, { allowed, body }) {
  const original = childProcess.execFileSync;
  t.mock.method(childProcess, 'execFileSync', (file, args, options) => (
    args.includes('preamble-check')
      ? JSON.stringify({ closure_allowed: allowed })
      : original(file, args, options)
  ));
  const pull = {
    number: 6339, state: 'open', title: 'Record runner evidence', body,
    head: { sha: 'abc123', ref: 'feature/evidence' }, base: { ref: 'main' }, labels: [],
  };
  const failures = [];
  let updates = 0;
  const args = {
    github: {
      paginate: async () => [],
      graphql: async () => ({ repository: { ref: { branchProtectionRule: null } } }),
      rest: {
        pulls: {
          get: async () => ({ data: { ...pull } }),
          update: async (update) => { pull.body = update.body; updates += 1; },
        },
        issues: {
          get: async () => ({ data: { body: ISSUE_BODY, labels: [] } }),
          listComments: async () => ({ data: [] }),
        },
        actions: {
          listWorkflowRunsForRepo: async () => ({ data: { workflow_runs: [] } }),
          listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
        },
      },
    },
    core: { info() {}, debug() {}, warning() {}, error() {}, setFailed: (error) => failures.push(error) },
    inputs: {},
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' }, eventName: 'pull_request',
      payload: { pull_request: { number: 6339, head: { sha: 'abc123' } } },
    },
  };
  await run(args);
  await run(args);
  assert.deepEqual(failures, []);
  return { body: pull.body, updates };
}

test('a held tracking issue is not closed from any part of the PR body', async (t) => {
  const { body, updates } = await syncTrackingPr(t, {
    allowed: false,
    body: 'Closes #6318\n\n## Summary\nFixes stranske/Workflows#6318 and fixes octo/other#42.',
  });
  assert.match(body, /^Closes `#6318`$/m);
  assert.match(body, /Fixes `stranske\/Workflows#6318` and fixes octo\/other#42\./);
  assert.match(body, /^Refs #6318$/m);
  assert.match(body, /do not close `#6318`/);
  assert.equal(neutralizeClosingDirectives(body, {
    issueNumber: 6318, owner: 'stranske', repo: 'Workflows',
  }), body, 'no live directive for the held issue may remain');
  assert.equal(updates, 1, 'a second sync must not rewrite the body');
});

test('a ready tracking issue keeps authored and preamble closing directives', async (t) => {
  const { body } = await syncTrackingPr(t, { allowed: true, body: 'Closes #6318\n\nAuthored text.' });
  assert.equal(body.match(/^Closes #6318$/gm).length, 2);
});

test('buildStatusBlock copies no closing directive from the source issue', () => {
  const block = statusBlock({
    scope: 'Fixes #7 later',
    contextSection: '## Context for Agent\n- Resolves #8',
    tasks: `- [ ] ${HELD_TASK}`,
    acceptance: '- [ ] Closes: octo/other#9',
  });
  assert.match(block, /Fixes `#7` later/);
  assert.match(block, /Resolves `#8`/);
  assert.match(block, /do not close `#6318`\./);
  assert.match(block, /Closes: `octo\/other#9`/);
  assert.equal(neutralizeClosingDirectives(block), block);
});

test('buildStatusBlock keeps completion recorded under the original task wording', () => {
  const key = HELD_TASK.toLowerCase();
  const tasks = `- [ ] ${HELD_TASK}`;
  const old = `<!-- auto-status-summary:start -->\n- [x] ${HELD_TASK}\n<!-- auto-status-summary:end -->`;
  const first = statusBlock({ tasks, existingBody: old });
  for (const block of [
    first,
    statusBlock({ tasks, existingBody: first }),
    statusBlock({ tasks, connectorStates: new Map([[key, true]]) }),
  ]) {
    assert.match(block, /- \[x\] If fewer than ten .* do not close `#6318`\./);
  }
});

test('neutralizeClosingDirectives covers the reference forms GitHub closes', () => {
  for (const [input, expected] of [
    ['closes [#1](https://github.com/o/r/issues/1)', 'closes `#1`'],
    ['**Closes:** #1', '**Closes:** `#1`'],
    ['Resolves https://github.com/o/r/issues/1.', 'Resolves `https://github.com/o/r/issues/1`.'],
    ['Fixed GH-1', 'Fixed `GH-1`'],
    ['- a stray ` tick\n- fix #1 `code`', '- a stray ` tick\n- fix `#1` `code`'],
    ['```sh\nfix #1\n```\nfix #2', '```sh\nfix #1\n```\nfix `#2`'],
  ]) {
    assert.equal(neutralizeClosingDirectives(input), expected);
  }
  for (const input of [
    'Refs #1', 'prefixes #1', 'Closes the gap in #1', '`Closes #1`', '<!-- Closes #1 -->',
    '~~~\r\nCloses #1\r\n~~~\r\n', '```\nCloses #1\nunterminated',
    'Closes https://github.com/o/r/issues/1#issuecomment-2',
  ]) {
    assert.equal(neutralizeClosingDirectives(input), input);
  }
  const target = { issueNumber: 1, owner: 'o', repo: 'r' };
  const others = 'Closes #2, closes #12, closes x/r#1, closes https://github.com/x/r/issues/1';
  assert.equal(neutralizeClosingDirectives(others, target), others);
  assert.equal(neutralizeClosingDirectives('closes O/R#1', target), 'closes `O/R#1`');
  assert.equal(
    neutralizeClosingDirectives('closes https://github.com/o/r/issues/1', target),
    'closes `https://github.com/o/r/issues/1`',
  );
});
