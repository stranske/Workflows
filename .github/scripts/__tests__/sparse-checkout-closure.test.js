'use strict';

// The sweep workflows check out a hand-written list of files. The other tests run in a full
// checkout, so they cannot see a listed script that loads a file missing from the list.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');

const root = path.resolve(__dirname, '../../..');
const template = path.join(root, 'templates/consumer-repo');
const keepaliveLoop = './.github/scripts/keepalive_loop.js';
const reclaimClaims = './.github/scripts/belt_claim_reclaim.js';
const rateLimitReceipt = '.github/scripts/rate_limit_receipt.json';
const runNode = promisify(execFile);

// A consumer gets the template copy of a file where there is one, else the root file.
const WORKFLOWS = [
  {
    file: '.github/workflows/agents-keepalive-sweep.yml',
    sources: [root],
    entryPoints: { sweep: keepaliveLoop },
  },
  {
    file: 'templates/consumer-repo/.github/workflows/agents-keepalive-sweep.yml',
    sources: [template, root],
    entryPoints: {
      sweep_consolidated: keepaliveLoop,
      sweep_nonconsolidated: keepaliveLoop,
      reclaim_stale_belt_claims: reclaimClaims,
    },
  },
];

// Keep each job's checkout separate so a script cannot be tested with another job's files.
function checkoutListsByJob(text) {
  const [, jobBlock] = text.split(/^jobs:[ \t]*$/m);
  const [, ...jobParts] = jobBlock.split(/^ {2}([\w-]+):[ \t]*$/m);
  const checkouts = new Map();

  for (let index = 0; index < jobParts.length; index += 2) {
    const [job, body] = jobParts.slice(index, index + 2);
    const [, ...lists] = body.split(/^ *sparse-checkout: \|\n/m);
    if (lists.length === 0) continue;
    assert.equal(lists.length, 1, `${job} has more than one sparse checkout`);

    const listed = [];
    for (const line of lists[0].split('\n')) {
      const entry = line.trim();
      if (!entry.startsWith('.github/')) break;
      listed.push(entry);
    }
    const requires = [...body.matchAll(/require\(\s*['"](\.\/\.github\/[^'"]+)['"]\s*\)/g)];
    const loaded = [...new Set(requires.map((match) => match[1]))];
    checkouts.set(job, { listed, loaded });
  }
  return checkouts;
}

function stageCheckout(t, listed, sources) {
  const checkout = fs.mkdtempSync(path.join(os.tmpdir(), 'sparse-checkout-'));
  t.after(() => fs.rmSync(checkout, { recursive: true, force: true }));
  for (const entry of listed) {
    const source = sources.map((base) => path.join(base, entry)).find(fs.existsSync);
    assert.ok(source, `${entry} is listed and does not exist`);
    fs.cpSync(source, path.join(checkout, entry), { recursive: true });
  }
  return checkout;
}

function loadScripts(checkout, scripts) {
  const args = scripts.flatMap((script) => ['--require', script]);
  const run = runNode(process.execPath, [...args, '-'], { cwd: checkout });
  run.child.stdin.end();
  return run;
}

for (const { file, sources, entryPoints } of WORKFLOWS) {
  const checkouts = checkoutListsByJob(fs.readFileSync(path.join(root, file), 'utf8'));

  test(`${file} has a sparse checkout for each expected job`, () => {
    assert.deepEqual(new Set(checkouts.keys()), new Set(Object.keys(entryPoints)));
  });

  for (const [job, entryPoint] of Object.entries(entryPoints)) {
    const checkoutList = checkouts.get(job);
    test(`${file} ${job} loads its scripts from its own sparse checkout`, async (t) => {
      assert.ok(checkoutList, `${job} has no sparse checkout`);
      const { listed, loaded } = checkoutList;
      assert.ok(listed.length > 0, 'the list is empty');
      assert.ok(loaded.includes(entryPoint), `${job} does not load ${entryPoint}`);

      const checkout = stageCheckout(t, listed, sources);
      // The workflow loads these imports in order in the same Node process.
      await loadScripts(checkout, loaded);
    });

    if (entryPoint !== keepaliveLoop) continue;

    test(`${file} ${job} cannot load keepalive without the rate-limit receipt`, async (t) => {
      assert.ok(checkoutList, `${job} has no sparse checkout`);
      const { listed, loaded } = checkoutList;
      const preFixEntries = listed.filter((entry) => entry !== rateLimitReceipt);
      const checkout = stageCheckout(t, preFixEntries, sources);

      await assert.rejects(loadScripts(checkout, loaded), (error) => {
        assert.equal(error.code, 1);
        assert.match(error.stderr, /Cannot find module '\.\/rate_limit_receipt\.json'/);
        assert.match(
          error.stderr,
          /Require stack:\r?\n- .*rate_limit_receipt\.js\r?\n- .*keepalive_loop\.js/,
        );
        return true;
      });
    });
  }
}
