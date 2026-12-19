'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const os = require('node:os');
const path = require('node:path');
const fs = require('node:fs');
const { spawnSync } = require('node:child_process');
const { normalizeVendoredLock } = require('../ensure-vendored-npm-lock');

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

test('lock repair normalizes only the vendored minimatch entry', () => {
  for (const legacy of ['file:minimatch', 'file:node_modules/minimatch/minimatch']) {
    const lock = { packages: {
      'node_modules/minimatch': { resolved: legacy, version: '10.2.6' },
      'node_modules/other': { resolved: legacy },
    } };
    assert.equal(normalizeVendoredLock(lock), true);
    assert.deepEqual(lock.packages['node_modules/minimatch'], {
      resolved: 'file:node_modules/minimatch', version: '10.2.6',
    });
    assert.equal(lock.packages['node_modules/other'].resolved, legacy);
    assert.equal(normalizeVendoredLock(lock), false);
  }
});

const pins = [
  '@octokit/rest@20.0.2',
  '@octokit/plugin-retry@6.0.1',
  '@octokit/plugin-paginate-rest@9.1.5',
  '@octokit/auth-app@6.0.3',
  'lru-cache@10.4.3',
];

for (const prefix of ['', 'templates/consumer-repo']) {
  for (const vendorPresent of [true, false]) {
    test(`${prefix || 'Workflows'}: setup-api-client isolates npm with vendor ${vendorPresent ? 'present' : 'missing'}`, (t) => {
      const workspace = fs.mkdtempSync(path.join(os.tmpdir(), 'setup-api-client-test-'));
      t.after(() => fs.rmSync(workspace, { recursive: true, force: true }));
      const scriptsDir = path.join(workspace, '.github/scripts');
      const vendorAlias = path.join(scriptsDir, 'minimatch');
      const vendorManifest = path.join(scriptsDir, 'node_modules/minimatch/package.json');
      fs.mkdirSync(scriptsDir, { recursive: true });
      if (vendorPresent) {
        fs.mkdirSync(path.dirname(vendorManifest), { recursive: true });
        fs.writeFileSync(vendorManifest, '{"name":"minimatch","version":"10.2.6"}\n');
      }
      // Older consumer checkouts can still carry the alias and lifecycle metadata.
      fs.symlinkSync('node_modules/minimatch', vendorAlias);
      const manifest = JSON.stringify({
        scripts: { preinstall: 'exit 1' },
        dependencies: { minimatch: 'file:node_modules/minimatch' },
      });
      const lockData = JSON.parse(fs.readFileSync(path.join(__dirname, '../package-lock.json'), 'utf8'));
      lockData.packages[''].hasInstallScript = true;
      const lock = JSON.stringify(lockData);
      fs.writeFileSync(path.join(scriptsDir, 'package.json'), manifest);
      fs.writeFileSync(path.join(scriptsDir, 'package-lock.json'), lock);

      const bin = path.join(workspace, 'bin');
      fs.mkdirSync(bin);
      // Exercise the action's real Bash block without making the test depend on a registry.
      fs.writeFileSync(path.join(bin, 'npm'), `#!/usr/bin/env node
        const assert = require('node:assert/strict');
        const fs = require('node:fs');
        const path = require('node:path');
        const [verb, flag, prefix, ...args] = process.argv.slice(2);
        assert.equal(verb, 'install');
        assert.equal(flag, '--prefix', 'npm must receive a separate project prefix');
        assert.notEqual(prefix, process.cwd());
        assert.equal(process.env.npm_config_ignore_scripts, 'true');
        assert.deepEqual(JSON.parse(fs.readFileSync(path.join(prefix, 'package.json'))), { private: true });
        assert.deepEqual(args, ['--no-save', '--no-package-lock', '--location=project', ...${JSON.stringify(pins)}]);
        for (const spec of ${JSON.stringify(pins)}) {
          const versionAt = spec.lastIndexOf('@');
          const pkg = path.join(prefix, 'node_modules', spec.slice(0, versionAt));
          fs.mkdirSync(pkg, { recursive: true });
          fs.writeFileSync(path.join(pkg, 'package.json'), JSON.stringify({ version: spec.slice(versionAt + 1) }));
        }
        fs.writeFileSync(path.join(prefix, 'node_modules/.package-lock.json'), '{}');
        fs.writeFileSync(path.join(process.env.GITHUB_WORKSPACE, 'npm-prefix'), prefix);
      `, { mode: 0o755 });
      fs.writeFileSync(path.join(bin, 'sleep'), '#!/bin/sh\nexit 0\n', { mode: 0o755 });

      const actionDir = path.resolve(__dirname, '../../..', prefix, '.github/actions/setup-api-client');
      const action = fs.readFileSync(path.join(actionDir, 'action.yml'), 'utf8');
      const installStep = action.split('    - name: Install API client dependencies\n')[1];
      const install = installStep.split('      run: |\n')[1].split('\n    - name: ')[0];
      const result = spawnSync('bash', ['-e', '-o', 'pipefail', '-c', install.replace('${{ inputs.install_dir }}', '')], {
        cwd: workspace,
        env: { ...process.env, PATH: `${bin}${path.delimiter}${process.env.PATH}`,
          GITHUB_WORKSPACE: workspace, GITHUB_ACTION_PATH: actionDir, RUNNER_TEMP: workspace },
        encoding: 'utf8', timeout: 5000,
      });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stdout + result.stderr);
      assert.equal(fs.readFileSync(path.join(scriptsDir, 'package.json'), 'utf8'), manifest);
      assert.equal(fs.readFileSync(path.join(scriptsDir, 'package-lock.json'), 'utf8'), lock);
      assert.equal(fs.existsSync(path.join(scriptsDir, 'node_modules/.package-lock.json')), false);
      assert.equal(fs.existsSync(fs.readFileSync(path.join(workspace, 'npm-prefix'), 'utf8')), false);
      assert.equal(fs.readlinkSync(vendorAlias), 'node_modules/minimatch');
      assert.equal(fs.existsSync(path.join(vendorAlias, 'package.json')), vendorPresent);
      if (vendorPresent) {
        assert.equal(fs.readFileSync(vendorManifest, 'utf8'), '{"name":"minimatch","version":"10.2.6"}\n');
      }
      for (const spec of pins) {
        const versionAt = spec.lastIndexOf('@');
        const metadata = require(path.join(scriptsDir, 'node_modules', spec.slice(0, versionAt), 'package.json'));
        assert.equal(metadata.version, spec.slice(versionAt + 1));
      }
    });
  }
}
