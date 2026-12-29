'use strict';

// The sweep workflows check out a hand-written list of files. The other tests run in a full
// checkout, so they cannot see a listed script that loads a file missing from the list.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const root = path.resolve(__dirname, '../../..');
const template = path.join(root, 'templates/consumer-repo');

// A consumer gets the template copy of a file where there is one, else the root file.
const WORKFLOWS = [
  { file: '.github/workflows/agents-keepalive-sweep.yml', sources: [root], lists: 1 },
  {
    file: 'templates/consumer-repo/.github/workflows/agents-keepalive-sweep.yml',
    sources: [template, root],
    lists: 3,
  },
];

// Each checkout list with the scripts that are loaded between it and the next list.
function checkoutLists(text) {
  return text
    .split(/^ *sparse-checkout: \|\n/m)
    .slice(1)
    .map((part) => {
      const listed = [];
      for (const line of part.split('\n')) {
        const entry = line.trim();
        if (!entry.startsWith('.github/')) break;
        listed.push(entry);
      }
      const loaded = [...part.matchAll(/require\(\s*['"](\.\/\.github\/[^'"]+)['"]\s*\)/g)];
      return { listed, loaded: [...new Set(loaded.map((match) => match[1]))] };
    });
}

for (const { file, sources, lists } of WORKFLOWS) {
  const found = checkoutLists(fs.readFileSync(path.join(root, file), 'utf8'));

  test(`${file} has ${lists} checkout list(s) with loaded scripts`, () => {
    assert.equal(found.length, lists);
    for (const { listed, loaded } of found) {
      assert.ok(listed.length > 0, 'the list is empty');
      assert.ok(loaded.length > 0, 'no loaded script was found');
    }
  });

  found.forEach(({ listed, loaded }, index) => {
    test(`${file} list ${index + 1} holds every file its scripts load`, (t) => {
      const checkout = fs.mkdtempSync(path.join(os.tmpdir(), 'sparse-checkout-'));
      t.after(() => fs.rmSync(checkout, { recursive: true, force: true }));
      for (const entry of listed) {
        const source = sources.map((base) => path.join(base, entry)).find(fs.existsSync);
        assert.ok(source, `${entry} is listed and does not exist`);
        fs.cpSync(source, path.join(checkout, entry), { recursive: true });
      }
      for (const script of loaded) {
        const result = spawnSync(process.execPath, ['-e', `require(${JSON.stringify(script)})`], {
          cwd: checkout,
          encoding: 'utf8',
        });
        assert.equal(result.status, 0, `${script} does not load:\n${result.stderr}`);
      }
    });
  });
}
