'use strict';

const fs = require('node:fs');
const path = require('node:path');

const VENDORED_RESOLUTION = 'file:node_modules/minimatch';
const LEGACY_RESOLUTIONS = new Set(['file:minimatch', `${VENDORED_RESOLUTION}/minimatch`]);

function normalizeVendoredLock(lock) {
  const entry = lock.packages?.['node_modules/minimatch'];
  if (!LEGACY_RESOLUTIONS.has(entry?.resolved)) {
    return false;
  }
  entry.resolved = VENDORED_RESOLUTION;
  return true;
}

if (require.main === module) {
  const lockPath = path.join(__dirname, 'package-lock.json');
  const lock = JSON.parse(fs.readFileSync(lockPath, 'utf8'));
  if (normalizeVendoredLock(lock)) {
    fs.writeFileSync(lockPath, `${JSON.stringify(lock, null, 2)}\n`);
  }
}

module.exports = { normalizeVendoredLock };
