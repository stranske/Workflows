'use strict';

const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const scriptsDir = __dirname;
const lockPath = path.join(scriptsDir, 'package-lock.json');
const aliasHelper = path.join(scriptsDir, '../actions/setup-api-client/create_vendor_aliases.js');

const EXPECTED_MINIMATCH_RESOLVED = 'file:node_modules/minimatch';

function prepareAliases() {
  if (!fs.existsSync(aliasHelper)) {
    return;
  }
  const result = spawnSync(process.execPath, [aliasHelper, scriptsDir], { stdio: 'inherit' });
  if (result.status !== 0) {
    process.exit(result.status ?? 1);
  }
}

function normalizeLock() {
  if (!fs.existsSync(lockPath)) {
    return false;
  }
  const lock = JSON.parse(fs.readFileSync(lockPath, 'utf8'));
  let changed = false;
  for (const entry of Object.values(lock.packages || {})) {
    if (!entry || typeof entry.resolved !== 'string') {
      continue;
    }
    const { resolved } = entry;
    if (resolved === `${EXPECTED_MINIMATCH_RESOLVED}/minimatch`) {
      entry.resolved = EXPECTED_MINIMATCH_RESOLVED;
      changed = true;
      continue;
    }
    if (resolved.includes('node_modules/minimatch/minimatch')) {
      entry.resolved = EXPECTED_MINIMATCH_RESOLVED;
      changed = true;
    }
  }
  if (changed) {
    fs.writeFileSync(lockPath, `${JSON.stringify(lock, null, 2)}\n`, 'utf8');
  }
  return changed;
}

function main() {
  const args = new Set(process.argv.slice(2));
  if (!args.has('--normalize-only')) {
    prepareAliases();
  }
  if (args.has('--aliases-only')) {
    return;
  }
  normalizeLock();
}

if (require.main === module) {
  main();
}

module.exports = { EXPECTED_MINIMATCH_RESOLVED, normalizeLock, prepareAliases };