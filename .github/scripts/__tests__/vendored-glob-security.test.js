'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { spawnSync } = require('node:child_process');

for (const prefix of ['.github/scripts', 'templates/consumer-repo/.github/scripts']) {
  const root = path.resolve(__dirname, '../../..', prefix);
  test(`${prefix}: stable patched vendored releases and bounded expansion`, () => {
    const minimatchPackage = require(path.join(root, 'node_modules/minimatch/package.json'));
    const bracePackage = require(path.join(root, 'node_modules/brace-expansion/package.json'));
    assert.equal(minimatchPackage.version, '10.2.6');
    assert.equal(bracePackage.version, '5.0.12');
    assert.equal(minimatchPackage.scripts, undefined);
    assert.equal(bracePackage.scripts, undefined);
    const { minimatch } = require(path.join(root, 'node_modules/minimatch'));
    const { expand } = require(path.join(root, 'node_modules/brace-expansion'));
    assert.equal(minimatch('src/test7.js', 'src/{test,check}[0-9].js'), true);
    assert.deepEqual(expand('{a,b}{c,d}', { max: 2 }), ['ac', 'ad']);
    assert.deepEqual(expand('{a,b}{c,d}', { maxLength: 4 }), ['ac', 'ad']);
  });
  test(`${prefix}: nesting and rewrite limits bound pathological inputs`, () => {
    // A subprocess timeout also bounds a regression that restores runaway work.
    const probe = spawnSync(process.execPath, ['-e', `
      const assert = require('node:assert/strict');
      const { expand } = require(${JSON.stringify(path.join(root, 'node_modules/brace-expansion'))});
      const nested = '{'.repeat(1024) + 'a,b' + '}'.repeat(1024);
      assert.deepEqual(expand(nested, { maxDepth: 2 }), [nested]);
      const tail = '{a},b}'.repeat(199);
      const rewriteHeavy = '{a},b}' + tail;
      assert.deepEqual(expand(rewriteHeavy, { maxRewrites: 0 }), [rewriteHeavy]);
      assert.deepEqual(expand(rewriteHeavy, { maxRewrites: 1 }), ['a}' + tail, 'b' + tail]);
    `], { encoding: 'utf8', timeout: 5000 });
    assert.equal(probe.error, undefined);
    assert.equal(probe.status, 0, probe.stdout + probe.stderr);
  });
}

test('lock metadata matches the actual vendored versions without prerelease suffixes', () => {
  const root = path.resolve(__dirname, '..');
  const lock = JSON.parse(fs.readFileSync(path.join(root, 'package-lock.json'), 'utf8'));
  for (const name of ['minimatch', 'brace-expansion']) {
    const metadata = require(path.join(root, 'node_modules', name, 'package.json'));
    assert.equal(lock.packages[`node_modules/${name}`].version, metadata.version);
    assert.match(metadata.version, /^\d+\.\d+\.\d+$/);
  }
  assert.equal(lock.packages[''].dependencies.minimatch, 'file:node_modules/minimatch');
  assert.equal(lock.packages['node_modules/minimatch'].resolved, 'file:node_modules/minimatch');
});

test('create_vendor_aliases preserves pre-existing alias pointing to vendored package', () => {
  const helperPath = path.resolve(__dirname, '../../actions/setup-api-client/create_vendor_aliases.js');
  const scriptsDir = path.resolve(__dirname, '..');

  // Verify minimatch symlink exists and points to node_modules/minimatch
  const minimatchLink = path.join(scriptsDir, 'minimatch');
  assert.ok(fs.existsSync(minimatchLink));
  assert.ok(fs.lstatSync(minimatchLink).isSymbolicLink());
  assert.equal(fs.readlinkSync(minimatchLink), 'node_modules/minimatch');

  // Run create_vendor_aliases.js on the scripts directory
  const result = spawnSync(process.execPath, [helperPath, scriptsDir], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), '', 'Should output empty string when pre-existing alias is preserved');

  // Verify minimatch symlink is still intact and unchanged
  assert.ok(fs.existsSync(minimatchLink));
  assert.ok(fs.lstatSync(minimatchLink).isSymbolicLink());
  assert.equal(fs.readlinkSync(minimatchLink), 'node_modules/minimatch');
});

test('create_vendor_aliases creates and outputs new alias for missing vendored dep', () => {
  const helperPath = path.resolve(__dirname, '../../actions/setup-api-client/create_vendor_aliases.js');

  // Create a temporary directory with package.json that references a vendored dep
  const tmpDir = fs.mkdtempSync(path.join('/tmp', 'venda-'));
  try {
    const pkgPath = path.join(tmpDir, 'package.json');
    fs.writeFileSync(pkgPath, JSON.stringify({
      private: true,
      dependencies: {
        'brace-expansion': 'file:node_modules/brace-expansion'
      }
    }, null, 2));

    // Create node_modules with brace-expansion
    const nodeModulesDir = path.join(tmpDir, 'node_modules');
    const braceExpansionDir = path.join(nodeModulesDir, 'brace-expansion');
    fs.mkdirSync(braceExpansionDir, { recursive: true });
    fs.writeFileSync(path.join(braceExpansionDir, 'package.json'), JSON.stringify({
      name: 'brace-expansion',
      version: '5.0.12'
    }, null, 2));

    // Run create_vendor_aliases.js
    const result = spawnSync(process.execPath, [helperPath, tmpDir], { encoding: 'utf8' });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout.trim(), 'brace-expansion', 'Should output the created alias name');

    // Verify the alias was created
    const aliasPath = path.join(tmpDir, 'brace-expansion');
    assert.ok(fs.existsSync(aliasPath));
    assert.ok(fs.statSync(aliasPath).isDirectory());
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
