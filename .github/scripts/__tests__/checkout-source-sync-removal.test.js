'use strict';

// Regression guard for Workflows #5527 / Trend_Model_Project #6265 (source fix:
// `.github/sync-manifest.yml` `removals[].skip_repos` for Trend, not a root
// `checkout_source.js` restore — that helper was retired in #5469):
// `.github/scripts/checkout_source.js` and the three companion helpers retired
// in #5469 are still imported at file scope by receiver-owned tests under
// `.github/scripts/__tests__/` in `stranske/Trend_Model_Project`. The compiled
// sync manifest must skip those four removals for Trend_Model_Project while
// continuing to retire them in other registered consumers.
const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const { createRequire } = require('node:module');
const os = require('node:os');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '../../..');
const TREND_REPO = 'stranske/Trend_Model_Project';
const OTHER_CONSUMER_REPO = 'stranske/Template';

const TREND_TESTED_HELPERS = [
  {
    target: '.github/scripts/checkout_source.js',
    suite: '.github/scripts/__tests__/checkout_source.test.js',
    suiteName: 'checkout_source.test.js',
    relativeRequire: '../checkout_source.js',
  },
  {
    target: '.github/scripts/agents_belt_scan.js',
    suite: '.github/scripts/__tests__/agents-belt-scan.test.js',
    suiteName: 'agents-belt-scan.test.js',
    relativeRequire: '../agents_belt_scan.js',
  },
  {
    target: '.github/scripts/agents_pr_meta_keepalive.js',
    suite: '.github/scripts/__tests__/agents-pr-meta-keepalive.test.js',
    suiteName: 'agents-pr-meta-keepalive.test.js',
    relativeRequire: '../agents_pr_meta_keepalive.js',
  },
  {
    target: '.github/scripts/keepalive_worker_gate.js',
    suite: '.github/scripts/__tests__/keepalive-worker-gate.test.js',
    suiteName: 'keepalive-worker-gate.test.js',
    relativeRequire: '../keepalive_worker_gate.js',
  },
];

function compileLiveManifestAndPreview() {
  const raw = execFileSync(
    'python3',
    [
      '-c',
      [
        'import json',
        'from pathlib import Path',
        'from scripts.list_registered_consumer_repos import extract_repos',
        'from scripts.select_consumer_sync_phase import select_phase',
        'from scripts.sync_manifest_compiler import compile_manifest',
        'root = Path.cwd()',
        'plan = compile_manifest(root / ".github/sync-manifest.yml", repo_root=root).to_plan()',
        'registered = extract_repos(root / ".github/workflows/maint-68-sync-consumer-repos.yml", require_block=True)',
        'canaries = json.loads((root / "config/consumer_sync_canaries.json").read_text(encoding="utf-8"))["canaries"]',
        'preview = select_phase(plan, phase="preview", registered_repos=registered, canaries=canaries)',
        'print(json.dumps({"plan": plan, "preview": preview}))',
      ].join('\n'),
    ],
    { cwd: ROOT, encoding: 'utf8', timeout: 15000 }
  );
  return JSON.parse(raw);
}

function applyMaint68Removals(consumerRoot, removals, currentRepo) {
  const applicable = removals.filter(
    (item) => !(item.skip_repos || []).includes(currentRepo)
  );
  for (const item of applicable) {
    fs.rmSync(path.join(consumerRoot, item.target), { force: true });
  }
}

function createReceiverFixture(prefix) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  for (const helper of TREND_TESTED_HELPERS) {
    const helperPath = path.join(dir, helper.target);
    const suitePath = path.join(dir, helper.suite);
    fs.mkdirSync(path.dirname(helperPath), { recursive: true });
    fs.mkdirSync(path.dirname(suitePath), { recursive: true });
    fs.writeFileSync(
      helperPath,
      `'use strict';\nmodule.exports = { target: ${JSON.stringify(helper.target)} };\n`,
      'utf8'
    );
    fs.writeFileSync(
      suitePath,
      `'use strict';\nrequire(${JSON.stringify(helper.relativeRequire)});\n`,
      'utf8'
    );
  }
  return dir;
}

const { plan, preview } = compileLiveManifestAndPreview();

test('sync manifest preserves checkout_source.js and companion helpers for Trend receiver tests', () => {
  const copyTargets = new Set(plan.entries.map((entry) => entry.target));
  const removalsByTarget = new Map(plan.removals.map((entry) => [entry.target, entry]));

  for (const helper of TREND_TESTED_HELPERS) {
    assert.equal(
      copyTargets.has(helper.target),
      false,
      `${helper.target} must not be copy-synced into consumers`
    );
    const removal = removalsByTarget.get(helper.target);
    assert.ok(removal, `expected ${helper.target} under compiled removals`);
    assert.equal(
      (removal.skip_repos || []).includes(TREND_REPO),
      true,
      `${helper.target} removal must skip ${TREND_REPO} while ${helper.suiteName} imports it`
    );
    assert.match(
      String((removal.skip_reasons || {})[TREND_REPO] || ''),
      new RegExp(helper.suiteName.replace(/\./g, '\\.')),
      `${helper.target} skip reason for ${TREND_REPO} must cite ${helper.suiteName}`
    );
  }

  const diffsByRepo = new Map(
    preview.prospective_diffs.map((row) => [row.repo, new Set(row.affected_paths)])
  );
  const trendAffected = diffsByRepo.get(TREND_REPO);
  const otherAffected = diffsByRepo.get(OTHER_CONSUMER_REPO);
  assert.ok(trendAffected, `missing prospective diff row for ${TREND_REPO}`);
  assert.ok(otherAffected, `missing prospective diff row for ${OTHER_CONSUMER_REPO}`);

  for (const helper of TREND_TESTED_HELPERS) {
    assert.equal(
      trendAffected.has(helper.target),
      false,
      `${TREND_REPO} prospective diff must omit ${helper.target}`
    );
    assert.equal(
      otherAffected.has(helper.target),
      true,
      `${OTHER_CONSUMER_REPO} prospective diff must still remove ${helper.target}`
    );
  }
});

test('applying compiled removals keeps Trend file-scope test requires resolvable and retires helpers elsewhere', (t) => {
  const trendDir = createReceiverFixture('trend-sync-removals-');
  const otherDir = createReceiverFixture('other-sync-removals-');
  t.after(() => {
    fs.rmSync(trendDir, { recursive: true, force: true });
    fs.rmSync(otherDir, { recursive: true, force: true });
  });

  applyMaint68Removals(trendDir, plan.removals, TREND_REPO);
  applyMaint68Removals(otherDir, plan.removals, OTHER_CONSUMER_REPO);

  for (const helper of TREND_TESTED_HELPERS) {
    const trendRequire = createRequire(path.join(trendDir, helper.suite));
    assert.deepEqual(trendRequire(helper.relativeRequire), {
      target: helper.target,
    });

    const otherRequire = createRequire(path.join(otherDir, helper.suite));
    assert.throws(
      () => otherRequire(helper.relativeRequire),
      { code: 'MODULE_NOT_FOUND' },
      `expected ${helper.suiteName} to fail with MODULE_NOT_FOUND when ${helper.target} is removed`
    );
  }
});
