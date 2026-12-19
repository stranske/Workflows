'use strict';

const { execFile } = require('node:child_process');
const { mkdtemp, rm } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { promisify } = require('node:util');

async function withPublicGit(registry, run) {
  const approved = new Set([...registry, 'stranske/Workflows']);
  const scratch = await mkdtemp(join(tmpdir(), 'no-impact-git-'));
  const git = (cwd, ...args) => promisify(execFile)('git',
    ['-c', 'credential.helper=', '-c', 'http.followRedirects=false', ...args], {
      cwd, timeout: 18000, encoding: 'buffer', maxBuffer: 1024 * 1024,
      env: {
        PATH: process.env.PATH,
        GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: '/dev/null',
        GIT_TERMINAL_PROMPT: '0', GIT_CONFIG_COUNT: '0',
        GIT_CEILING_DIRECTORIES: scratch, LC_ALL: 'C',
      },
    });
  const remote = repo => {
    if (!approved.has(repo) || !/^stranske\/[\w.-]+$/.test(repo)) {
      throw new Error('no_impact_unknown_public_repository');
    }
    return `https://github.com/${repo}.git`;
  };
  const readRef = async (repo, ref = 'HEAD') => {
    if (!['HEAD', 'refs/heads/sync/workflows-candidate', 'refs/heads/sync/workflows-delivery'].includes(ref)) {
      throw new Error('no_impact_unknown_public_ref');
    }
    const { stdout } = await git(scratch, 'ls-remote', '--exit-code', '--symref', remote(repo), ref);
    const lines = stdout.toString('utf8').trim().split('\n');
    if (ref === 'HEAD' && lines.shift() !== 'ref: refs/heads/main\tHEAD') {
      throw new Error(`no_impact_unknown_main:${repo}`);
    }
    const [sha, name] = lines[0].split('\t');
    if (lines.length !== 1 || name !== ref || !/^[a-f0-9]{40}$/.test(sha)) {
      throw new Error(`no_impact_unknown_ref:${repo}:${ref}`);
    }
    return sha;
  };
  const readHead = repo => readRef(repo);
  const repositories = new Map();
  const readBytes = async (repo, ref, file) => {
    if (!/^[0-9a-f]{40}$/.test(ref) || !/^[\w./-]+$/.test(file)
      || file.split('/').some(part => part === '' || part === '.' || part === '..')) {
      throw new Error('no_impact_unbound_git_path');
    }
    const key = repo + '@' + ref;
    if (!repositories.has(key)) {
      repositories.set(key, (async () => {
        const source = remote(repo);
        const directory = await mkdtemp(join(scratch, 'objects-'));
        await git(directory, 'init', '--bare');
        await git(directory, 'remote', 'add', 'origin', source);
        await git(directory, 'config', 'remote.origin.promisor', 'true');
        await git(directory, 'config', 'remote.origin.partialclonefilter', 'blob:none');
        await git(directory, 'fetch', '--no-tags', '--depth=1', '--filter=blob:none', 'origin', ref);
        const { stdout } = await git(directory, 'rev-parse', 'FETCH_HEAD');
        if (stdout.toString('utf8').trim() !== ref) throw new Error('no_impact_git_commit_changed');
        return directory;
      })());
    }
    const directory = await repositories.get(key);
    const leaf = await git(directory, 'ls-tree', '-z', ref, '--', file);
    if (!/^100(644|755) blob [a-f0-9]{40}\t[^\0]+\0$/.test(leaf.stdout.toString('utf8'))) {
      throw new Error(`no_impact_expected_tracked_file:${repo}:${file}`);
    }
    return (await git(directory, 'cat-file', 'blob', `${ref}:${file}`)).stdout;
  };
  try {
    return await run({ readHead, readRef, readBytes });
  } finally {
    await rm(scratch, { recursive: true, force: true });
  }
}

module.exports = { withPublicGit };
