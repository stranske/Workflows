const assert = require('node:assert/strict');
const { test } = require('node:test');
const { collectRunWindow } = require('../dependency_sync_run_window.js');

const start = new Date('2026-10-01T00:00:00Z');
const end = new Date('2026-10-01T01:00:00Z');
function fixture(rows, calls) {
  return async ({ created, page, per_page }) => {
    calls.push({ created, page });
    const [lo, hi] = created.split('..').map(Date.parse);
    const selected = rows.filter((row) => Date.parse(row.created_at) >= lo && Date.parse(row.created_at) <= hi);
    if (page > 10) throw new Error('GitHub filtered pagination ceiling');
    return { data: { total_count: selected.length, workflow_runs: selected.slice((page - 1) * per_page, page * per_page) } };
  };
}
test('collects every page of a sparse window', async () => {
  const rows = Array.from({ length: 205 }, (_, id) => ({ id, created_at: start.toISOString() }));
  const calls = [];
  assert.equal((await collectRunWindow({ start, end, listPage: fixture(rows, calls) })).length, 205);
  assert.deepEqual(calls.map((call) => call.page), [1, 2, 3]);
});
test('splits a dense bounded window before the filtered pagination ceiling', async () => {
  const rows = Array.from({ length: 2401 }, (_, id) => ({ id, created_at: new Date(+start + id * 1000).toISOString() }));
  const calls = [];
  const result = await collectRunWindow({ start, end, listPage: fixture(rows, calls) });
  assert.equal(result.length, rows.length);
  assert.equal(new Set(result.map((row) => row.id)).size, rows.length);
  assert.ok(calls.length > 3);
  assert.ok(calls.every((call) => call.page <= 10));
});
test('retains and deduplicates inclusive split-boundary rows', async () => {
  const rows = Array.from({ length: 1001 }, (_, id) => ({ id, created_at: new Date(+start + (id % 2 ? 1800 : 1) * 1000).toISOString() }));
  const result = await collectRunWindow({ start, end, listPage: fixture(rows, []) });
  assert.equal(result.length, 1001);
});
test('an unsplittable one-second dense interval is UNKNOWN, never a complete partial list', async () => {
  const rows = Array.from({ length: 1001 }, (_, id) => ({ id, created_at: start.toISOString() }));
  await assert.rejects(collectRunWindow({ start, end: new Date(+start + 1000), listPage: fixture(rows, []) }), /cannot completely collect/);
});
test('a failed page rejects the entire collection instead of publishing partial success', async () => {
  const rows = Array.from({ length: 205 }, (_, id) => ({ id, created_at: start.toISOString() }));
  const list = fixture(rows, []);
  await assert.rejects(collectRunWindow({ start, end, listPage: (params) => {
    if (params.page === 2) throw new Error('transport unavailable');
    return list(params);
  } }), /transport unavailable/);
});

test('duplicate or missing pages cannot satisfy completeness', async () => {
  const rows = Array.from({ length: 205 }, (_, id) => ({ id, created_at: start.toISOString() }));
  const list = fixture(rows, []);
  await assert.rejects(collectRunWindow({ start, end, listPage: (params) => list({ ...params, page: 1 }) }), /incomplete workflow-run pages/);
});

test('subdivision cannot silently lose a parent-observed run', async () => {
  const rows = Array.from({ length: 1000 }, (_, id) => ({ id, created_at: new Date(+start + id * 2000).toISOString() }));
  const childList = fixture(rows, []);
  await assert.rejects(collectRunWindow({ start, end, listPage: (params) => {
    if (params.created === `${start.toISOString()}..${end.toISOString()}`) {
      return { data: { total_count: 1001, workflow_runs: [{ id: 1001, created_at: start.toISOString() }, ...rows.slice(0, 99)] } };
    }
    return childList(params);
  } }), /subdivision.*incomplete|window changed/);
});

test('same-count substitution cannot erase a parent-observed identity', async () => {
  const rows = Array.from({ length: 1001 }, (_, id) => ({ id, created_at: new Date(+start + id * 2000).toISOString() }));
  const childList = fixture(rows, []);
  await assert.rejects(collectRunWindow({ start, end, listPage: (params) => {
    if (params.created === `${start.toISOString()}..${end.toISOString()}`) {
      return { data: { total_count: 1001, workflow_runs: [{ id: 2001, created_at: start.toISOString() }, ...rows.slice(0, 99)] } };
    }
    return childList(params);
  } }), /subdivision.*incomplete|window changed/);
});

test('documented 2,500+ totals trigger subdivision rather than unavailable collection', async () => {
  const rows = Array.from({ length: 3001 }, (_, id) => ({ id, created_at: new Date(+start + id * 1000).toISOString() }));
  for (const total_count of ['2,500+', '2500+']) {
    const list = fixture(rows, []);
    const result = await collectRunWindow({ start, end, listPage: (params) => {
      if (params.created === `${start.toISOString()}..${end.toISOString()}`) {
        return { data: { total_count, workflow_runs: rows.slice(0, 100) } };
      }
      return list(params);
    } });
    assert.equal(result.length, rows.length);
  }
});

test('a capped parent still requires its observed identities and lower bound', async () => {
  const rows = Array.from({ length: 2001 }, (_, id) => ({ id, created_at: new Date(+start + id * 1000).toISOString() }));
  const list = fixture(rows, []);
  await assert.rejects(collectRunWindow({ start, end, listPage: (params) => {
    if (params.created === `${start.toISOString()}..${end.toISOString()}`) return { data: { total_count: '2,500+', workflow_runs: rows.slice(0, 100) } };
    return list(params);
  } }), /subdivision.*incomplete|window changed/);
});

test('numeric 2500 is an API cap, not proof of an exact parent cardinality', async () => {
  for (const size of [2500, 3001]) {
    const rows = Array.from({ length: size }, (_, id) => ({ id, created_at: new Date(+start + id * 1000).toISOString() }));
    const list = fixture(rows, []);
    const result = await collectRunWindow({ start, end, listPage: async (params) => {
      const response = await list(params);
      response.data.total_count = Math.min(2500, response.data.total_count);
      return response;
    } });
    assert.equal(result.length, size);
  }
});

test('numeric capped parents cannot lose observed identities or lower-bound cardinality', async () => {
  for (const size of [2499, 3001]) {
    const rows = Array.from({ length: size }, (_, id) => ({ id, created_at: new Date(+start + id * 1000).toISOString() }));
    const list = fixture(rows, []);
    await assert.rejects(collectRunWindow({ start, end, listPage: (params) => {
      if (params.created === `${start.toISOString()}..${end.toISOString()}`) {
        return { data: { total_count: 2500, workflow_runs: [{ id: 99999, created_at: start.toISOString() }, ...rows.slice(0, 99)] } };
      }
      return list(params);
    } }), /subdivision.*incomplete|window changed/);
  }
});

test('the actual workflow records collection failure and does not emit partial runs', async () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const source = fs.readFileSync(path.join(__dirname, '../../workflows/health-83-dependency-sync-efficiency.yml'), 'utf8');
  const begin = source.indexOf('try {\n                const runs = await collectRunWindow');
  const catchBlockEnd = source.indexOf('collectionFailures.push', begin);
  const finish = source.indexOf('              }\n', catchBlockEnd) + '              }\n'.length;
  assert.ok(begin >= 0 && finish > begin);
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const execute = new AsyncFunction('collectRunWindow', 'windowStart', 'windowEnd', 'owner', 'name', 'api', 'withRetry', 'sourceByPr', 'workflow_runs', 'collectionFailures', source.slice(begin, finish));
  const failures = [], runs = [];
  await execute(async () => { throw new Error('missing page'); }, start, end, 'stranske', 'Workflows', {}, () => {}, new Map(), runs, failures);
  assert.deepEqual(runs, []);
  assert.deepEqual(failures, ['stranske/Workflows: workflow runs: missing page']);
});

test('the monthly audit reports the complete inventory for a dense interval', async () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const vm = require('node:vm');
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-66-monthly-audit.yml'), 'utf8');
  const script = workflow.match(/runs=\$\(node - <<-'NODE'\n([\s\S]*?)\n\s*NODE\n/)[1];
  const rows = Array.from({ length: 1001 }, (_, id) => ({
    id, created_at: new Date(+start + id * 1000).toISOString(),
    name: 'Gate', conclusion: id % 2 ? 'success' : 'failure',
  }));
  const api = { rest: { actions: { listWorkflowRunsForRepo: fixture(rows, []) } } };
  const dependencies = {
    '@octokit/rest': { Octokit: class {} },
    './.github/scripts/github-api-with-retry.js': {
      createTokenAwareRetry: async () => ({ withRetry: (request) => request(api) }),
    },
    './.github/scripts/dependency_sync_run_window.js': { collectRunWindow },
  };
  let output;
  await vm.runInNewContext(script, {
    require: (name) => dependencies[name],
    console,
    process: {
      env: { GITHUB_REPOSITORY: 'example/project', START_DATE: start.toISOString(), END_DATE: end.toISOString() },
      stdout: { write: (json) => { output = JSON.parse(json); } },
      exit: (code) => { throw new Error(`monthly audit exited ${code}`); },
    },
  });
  assert.deepEqual(output, rows);
});
