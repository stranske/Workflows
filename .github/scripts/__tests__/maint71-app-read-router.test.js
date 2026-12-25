'use strict';

// Maint 71 owner-pool relief: REST reads go to the Workflows App, writes never do.
const test = require('node:test');
const assert = require('node:assert/strict');
const {
  APP_REST_READS,
  createAppReadRouter,
  formatAppReadStats,
  listMaint71PullRequests,
} = require('../consumer_sync/maint71_merge_sync_prs');

function fakeClient(label, calls, { failWith = null } = {}) {
  const method = (name) => async (params) => {
    calls.push(`${label}:${name}`);
    if (failWith) throw Object.assign(new Error(failWith.message || 'fail'), failWith);
    return { data: { via: label, name, params } };
  };
  const rest = {
    pulls: { get: method('pulls.get'), list: method('pulls.list'), listFiles: method('pulls.listFiles'),
      update: method('pulls.update'), merge: method('pulls.merge') },
    repos: { get: method('repos.get'), getCommit: method('repos.getCommit') },
    issues: { listComments: method('issues.listComments'), createComment: method('issues.createComment') },
    users: { getAuthenticated: method('users.getAuthenticated') },
  };
  return {
    rest,
    paginate: async (endpoint, params) => {
      calls.push(`${label}:paginate`);
      if (typeof endpoint === 'string') return [{ via: label, route: endpoint }];
      return [(await endpoint(params)).data];
    },
    graphql: async () => { calls.push(`${label}:graphql`); return {}; },
    request: async () => { calls.push(`${label}:request`); return {}; },
  };
}

function setup(appOptions = {}) {
  const calls = [];
  const owner = fakeClient('owner', calls);
  const app = fakeClient('app', calls, appOptions);
  const ownerWithRetry = (fn) => fn(owner);
  const router = createAppReadRouter({ ownerWithRetry, appClient: app });
  return { app, calls, owner, router };
}

test('a listed REST read is answered by the App and never touches the owner', async () => {
  const { calls, router } = setup();
  const res = await router.withRetry((client) => client.rest.repos.getCommit({ ref: 'abc' }));
  assert.equal(res.data.via, 'app');
  assert.deepEqual(calls, ['app:repos.getCommit']);
  assert.equal(router.stats.app, 1);
});

test('pagination over a listed read stays on the App', async () => {
  const { calls, router } = setup();
  const res = await router.withRetry((client) => client.paginate(client.rest.pulls.listFiles, { pull_number: 1 }));
  assert.equal(res[0].via, 'app');
  assert.deepEqual(calls, ['app:paginate', 'app:pulls.listFiles']);
});

test('a write never runs with the App token: the callback runs on the owner', async () => {
  const { calls, router } = setup();
  for (const write of [
    (c) => c.rest.pulls.update({ pull_number: 1 }),
    (c) => c.rest.pulls.merge({ pull_number: 1 }),
    (c) => c.rest.issues.createComment({ body: 'x' }),
  ]) {
    const res = await router.withRetry(write);
    assert.equal(res.data.via, 'owner');
  }
  assert.ok(calls.every((call) => call.startsWith('owner:')), calls.join(','));
  assert.equal(router.stats.owner_only, 3);
});

test('viewer-dependent reads, GraphQL and raw requests stay on the owner', async () => {
  const { calls, router } = setup();
  await router.withRetry((c) => c.rest.pulls.get({ pull_number: 1 }));
  await router.withRetry((c) => c.rest.repos.get({}));
  await router.withRetry((c) => c.rest.users.getAuthenticated());
  await router.withRetry((c) => c.graphql('query { viewer { login } }'));
  await router.withRetry((c) => c.request('GET /repos/o/r'));
  assert.deepEqual(calls, ['owner:pulls.get', 'owner:repos.get', 'owner:users.getAuthenticated',
    'owner:graphql', 'owner:request']);
  for (const key of ['pulls.get', 'repos.get', 'users.getAuthenticated']) assert.ok(!APP_REST_READS.has(key));
});

test('a read followed by a write in one callback re-runs wholly on the owner, with no App write', async () => {
  const { calls, router } = setup();
  await router.withRetry(async (c) => {
    await c.rest.issues.listComments({});
    return c.rest.issues.createComment({ body: 'x' });
  });
  assert.deepEqual(calls, ['app:issues.listComments', 'owner:issues.listComments', 'owner:issues.createComment']);
});

test('paginate over an endpoint the App did not hand out goes to the owner', async () => {
  const { calls, router } = setup();
  const res = await router.withRetry((c) => c.paginate('GET /repos/{owner}/{repo}/pulls', {}));
  assert.equal(res[0].via, 'owner');
  assert.deepEqual(calls, ['owner:paginate']);
});

test('an App error is never the answer: the owner client answers instead', async () => {
  const { calls, router } = setup({ failWith: { status: 404, message: 'Not Found' } });
  const res = await router.withRetry((c) => c.rest.repos.getCommit({ ref: 'abc' }));
  assert.equal(res.data.via, 'owner');
  assert.deepEqual(calls, ['app:repos.getCommit', 'owner:repos.getCommit']);
  assert.deepEqual(router.stats.fallback_reasons, { 404: 1 });
});

test('an App secondary-limit 429 stops App requests for Retry-After seconds', async (t) => {
  const start = Date.parse('2026-12-12T12:00:00Z');
  t.mock.timers.enable({ apis: ['Date'], now: start });
  const calls = [];
  const app = fakeClient('app', calls);
  const owner = fakeClient('owner', calls);
  const ownerWithRetry = t.mock.fn((fn) => fn(owner));
  const router = createAppReadRouter({ ownerWithRetry, appClient: app });
  let retryAfterSeconds = 60;
  let rateLimitedUntil = start + retryAfterSeconds * 1000;
  const rateLimited = (endpoint) => async (params) => {
    const result = await endpoint(params);
    if (Date.now() < rateLimitedUntil) {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 429,
        response: { headers: { 'retry-after': String(retryAfterSeconds) } },
      });
    }
    return result;
  };
  t.mock.method(app.rest.repos, 'getCommit', rateLimited(app.rest.repos.getCommit));
  t.mock.method(app.rest.pulls, 'list', rateLimited(app.rest.pulls.list));
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });
  const inventory = () => listMaint71PullRequests({
    owner: 'example', repo: 'consumer', withRetry: router.withRetry,
  });

  assert.equal((await router.withRetry(read)).data.via, 'owner');
  assert.deepEqual(calls, ['app:repos.getCommit', 'owner:repos.getCommit']);
  const initialFallbacks = ownerWithRetry.mock.callCount();
  assert.equal(initialFallbacks, 1);

  const firstFollowUp = calls.length;
  // The paginator's bookkeeping entry is separate from the REST request.
  const countAppRequests = () => calls.slice(firstFollowUp).filter((call) =>
    call.startsWith('app:') && call !== 'app:paginate').length;
  // One owner fallback can execute multiple REST calls when it replays a paginated callback.
  const countOwnerFallbacks = () => ownerWithRetry.mock.callCount() - initialFallbacks;
  for (const elapsed of [0, 0, 1]) {
    t.mock.timers.setTime(start + elapsed);
    assert.equal((await router.withRetry(read)).data.via, 'owner');
  }
  const earlyAppRequests = countAppRequests();
  const earlyOwnerFallbacks = countOwnerFallbacks();
  t.diagnostic(`Within 1 ms after the 429: ${earlyAppRequests} App requests, ${earlyOwnerFallbacks} owner PAT fallbacks`);

  t.mock.timers.setTime(start + 59_999);
  assert.equal((await inventory()).open[0].via, 'owner');

  const appRequests = countAppRequests();
  const ownerFallbacks = countOwnerFallbacks();
  t.diagnostic(`Through 59,999 ms after the 429: ${appRequests} App requests, ${ownerFallbacks} owner PAT fallbacks`);
  assert.equal(appRequests, 0);
  assert.equal(ownerFallbacks, 4);
  assert.deepEqual(calls.slice(firstFollowUp), [
    'owner:repos.getCommit', 'owner:repos.getCommit', 'owner:repos.getCommit',
    'owner:paginate', 'owner:pulls.list',
  ]);

  t.mock.timers.setTime(start + 60_000);
  assert.equal((await router.withRetry(read)).data.via, 'app');
  assert.equal((await inventory()).open[0].via, 'app');
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 4 });

  // Another 429 after recovery starts a new cooldown with its own deadline.
  const secondWindow = calls.length;
  t.mock.timers.setTime(start + 61_000);
  retryAfterSeconds = 5;
  rateLimitedUntil = start + 66_000;
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(rateLimitedUntil - 1);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(rateLimitedUntil);
  assert.equal((await router.withRetry(read)).data.via, 'app');
  assert.deepEqual(calls.slice(secondWindow), [
    'app:repos.getCommit', 'owner:repos.getCommit', 'owner:repos.getCommit', 'app:repos.getCommit',
  ]);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 2, cooldown: 5 });
});

test('a 429 on the open PR inventory sends both closed-head lookups to the owner', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 0 });
  const { app, calls, owner, router } = setup();
  const { list } = app.rest.pulls;
  t.mock.method(app.rest.pulls, 'list', async (params) => {
    const { data } = await list(params);
    if (params.state === 'open') {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 429,
        response: { headers: { 'retry-after': '60' } },
      });
    }
    return { data: [data] };
  });
  const ownerList = owner.rest.pulls.list;
  t.mock.method(owner.rest.pulls, 'list', async (params) => {
    const response = await ownerList(params);
    return params.state === 'closed' ? { data: [response.data] } : response;
  });

  const inventory = await listMaint71PullRequests({
    owner: 'example', repo: 'consumer', withRetry: router.withRetry, includeClosed: true,
  });

  assert.deepEqual(calls, [
    'app:paginate', 'app:pulls.list', 'owner:paginate', 'owner:pulls.list',
    'owner:pulls.list', 'owner:pulls.list',
  ]);
  assert.equal(inventory.open[0].via, 'owner');
  assert.deepEqual(inventory.closed.map(({ via, params }) => [via, params.head]), [
    ['owner', 'example:sync/workflows-candidate'],
    ['owner', 'example:sync/workflows-delivery'],
  ]);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 2 });
});

test('the advertised App cooldown starts when the 429 arrives and covers other repositories', async (t) => {
  const start = Date.parse('2026-12-12T12:00:00Z');
  t.mock.timers.enable({ apis: ['Date'], now: start });
  const { app, calls, router } = setup();
  const response = Promise.withResolvers();
  const { getCommit } = app.rest.repos;
  t.mock.method(app.rest.repos, 'getCommit', async (params) => {
    const result = await getCommit(params);
    return params.repo === 'first' ? response.promise : result;
  });
  const read = (repo) => router.withRetry((client) =>
    client.rest.repos.getCommit({ owner: 'example', repo, ref: 'abc' }));

  const initial = read('first');
  const receivedAt = start + 5_000;
  t.mock.timers.setTime(receivedAt);
  response.reject(Object.assign(new Error('You have exceeded a secondary rate limit.'), {
    status: 429,
    response: { headers: { 'retry-after': '60' } },
  }));
  assert.equal((await initial).data.via, 'owner');

  t.mock.timers.setTime(receivedAt + 59_999);
  assert.equal((await read('second')).data.via, 'owner');
  assert.deepEqual(calls, ['app:repos.getCommit', 'owner:repos.getCommit', 'owner:repos.getCommit']);

  t.mock.timers.setTime(receivedAt + 60_000);
  assert.equal((await read('second')).data.via, 'app');
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 1 });
});

test('a later in-flight 429 cannot shorten the advertised App cooldown', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 0 });
  const { app, calls, router } = setup({
    failWith: {
      status: 429,
      message: 'You have exceeded a secondary rate limit.',
      response: { headers: { 'retry-after': '60' } },
    },
  });
  const secondResponse = Promise.withResolvers();
  t.mock.method(app.rest.pulls, 'list', async () => {
    calls.push('app:pulls.list');
    await secondResponse.promise;
    throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
      status: 429,
      response: { headers: { 'retry-after': '1' } },
    });
  });
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });
  const pending = router.withRetry((client) => client.rest.pulls.list({}));
  await router.withRetry(read);
  t.mock.timers.setTime(1_000);
  secondResponse.resolve();
  await pending;

  t.mock.timers.setTime(59_999);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  assert.deepEqual(calls, [
    'app:pulls.list', 'app:repos.getCommit', 'owner:repos.getCommit',
    'owner:pulls.list', 'owner:repos.getCommit',
  ]);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 2, cooldown: 1 });
});

test('a later in-flight 429 extends the App cooldown beyond the original deadline', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 0 });
  const { app, calls, router } = setup();
  const laterResponse = Promise.withResolvers();
  const { getCommit } = app.rest.repos;
  t.mock.method(app.rest.repos, 'getCommit', async (params) => {
    const result = await getCommit(params);
    if (params.ref === 'later') await laterResponse.promise;
    if (params.ref === 'first' || params.ref === 'later') {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 429,
        response: { headers: { 'retry-after': '60' } },
      });
    }
    return result;
  });
  const read = (ref) => router.withRetry((client) => client.rest.repos.getCommit({ ref }));

  const pending = read('later');
  assert.equal((await read('first')).data.via, 'owner');
  t.mock.timers.setTime(1_000);
  laterResponse.resolve();
  assert.equal((await pending).data.via, 'owner');

  t.mock.timers.setTime(60_999);
  assert.equal((await read('follow-up')).data.via, 'owner');
  t.mock.timers.setTime(61_000);
  assert.equal((await read('follow-up')).data.via, 'app');
  assert.deepEqual(calls, [
    'app:repos.getCommit', 'app:repos.getCommit', 'owner:repos.getCommit',
    'owner:repos.getCommit', 'owner:repos.getCommit', 'app:repos.getCommit',
  ]);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 2, cooldown: 1 });
});

test('a secondary-limit 403 also pauses App reads and leaves owner-only routing available', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-12T12:00:00Z') });
  const { calls, router } = setup({
    failWith: {
      message: 'You have exceeded a secondary rate limit.',
      response: { status: 403, headers: { 'Retry-After': '60' } },
    },
  });
  const read = (client) => client.rest.pulls.list({});
  await router.withRetry(read);
  await router.withRetry((client) => client.rest.pulls.update({ pull_number: 1 }));
  await router.withRetry(read);

  assert.deepEqual(calls, ['app:pulls.list', 'owner:pulls.list', 'owner:pulls.update', 'owner:pulls.list']);
  assert.equal(router.stats.owner_only, 1);
  assert.deepEqual(router.stats.fallback_reasons, { 403: 1, cooldown: 1 });
});

test('the cooldown starts before the failing App callback finishes', async (t) => {
  const { calls, router } = setup({
    failWith: {
      message: 'You have exceeded a secondary rate limit.',
      status: 429,
      response: { headers: { 'retry-after': '60' } },
    },
  });
  t.mock.timers.enable({ apis: ['Date'], now: 0 });
  const rejected = Promise.withResolvers();
  const resume = Promise.withResolvers();
  const initial = router.withRetry(async (client) => {
    try {
      return await client.rest.repos.getCommit({ ref: 'abc' });
    } catch (error) {
      rejected.resolve();
      await resume.promise;
      throw error;
    }
  });

  await rejected.promise;
  const followUp = await router.withRetry((client) => client.rest.pulls.list({}));
  resume.resolve();

  assert.equal((await initial).data.via, 'owner');
  assert.equal(followUp.data.via, 'owner');
  assert.deepEqual(calls, ['app:repos.getCommit', 'owner:pulls.list', 'owner:repos.getCommit']);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 1 });
});

test('pagination already in progress starts no more App requests during cooldown', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-12T12:00:00Z') });
  const { app, calls, router } = setup();
  const firstPage = Promise.withResolvers();
  const nextPage = Promise.withResolvers();
  t.mock.method(app, 'paginate', async (endpoint, params) => {
    const first = await endpoint(params);
    firstPage.resolve();
    await nextPage.promise;
    const second = await endpoint(params);
    return [first.data, second.data];
  });
  const { getCommit } = app.rest.repos;
  t.mock.method(app.rest.repos, 'getCommit', async (params) => {
    await getCommit(params);
    throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
      status: 429,
      response: { headers: { 'retry-after': '60' } },
    });
  });

  const listing = router.withRetry((client) =>
    client.paginate(client.rest.pulls.listFiles, { pull_number: 1 }));
  await firstPage.promise;
  await router.withRetry((client) => client.rest.repos.getCommit({ ref: 'abc' }));
  nextPage.resolve();
  const files = await listing;

  assert.deepEqual(calls, [
    'app:pulls.listFiles', 'app:repos.getCommit', 'owner:repos.getCommit',
    'owner:paginate', 'owner:pulls.listFiles',
  ]);
  assert.equal(files[0].via, 'owner');
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 1 });
});

test('a 429 on a later App page starts the cooldown and replays the full listing on the owner', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 0 });
  const { app, calls, router } = setup();
  const { listFiles } = app.rest.pulls;
  app.rest.pulls.listFiles = Object.assign(async (params) => {
    const page = await listFiles(params);
    if (params.page === 2) {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 429,
        response: { headers: { 'retry-after': '60' } },
      });
    }
    return page;
  }, { endpoint: (params) => ({ ...params, page: 1 }) });
  t.mock.method(app, 'paginate', async (endpoint, params) => {
    const firstPage = endpoint.endpoint(params);
    const first = await endpoint(firstPage);
    const second = await endpoint({ ...firstPage, page: 2 });
    return [first.data, second.data];
  });

  const params = { pull_number: 1 };
  const files = await router.withRetry((client) => client.paginate(client.rest.pulls.listFiles, params));
  assert.deepEqual(files, [{ via: 'owner', name: 'pulls.listFiles', params }]);

  t.mock.timers.setTime(59_999);
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  assert.deepEqual(calls, [
    'app:pulls.listFiles', 'app:pulls.listFiles', 'owner:paginate', 'owner:pulls.listFiles',
    'owner:repos.getCommit',
  ]);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 1 });
});

test('the owner error still propagates when the owner fails too', async () => {
  const calls = [];
  const app = fakeClient('app', calls, { failWith: { status: 404 } });
  const owner = fakeClient('owner', calls, { failWith: { status: 404, message: 'owner says no' } });
  const router = createAppReadRouter({ ownerWithRetry: (fn) => fn(owner), appClient: app });
  await assert.rejects(router.withRetry((c) => c.rest.repos.getCommit({})), /owner says no/);
});

test('a failed owner fallback leaves the App cooldown in effect', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 0 });
  const calls = [];
  const app = fakeClient('app', calls, {
    failWith: {
      message: 'You have exceeded a secondary rate limit.',
      status: 429,
      response: { headers: { 'retry-after': '60' } },
    },
  });
  const owner = fakeClient('owner', calls, {
    failWith: { status: 503, message: 'Owner API unavailable' },
  });
  const router = createAppReadRouter({ ownerWithRetry: (fn) => fn(owner), appClient: app });
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });

  await assert.rejects(router.withRetry(read), /Owner API unavailable/);
  t.mock.timers.setTime(59_999);
  await assert.rejects(router.withRetry(read), /Owner API unavailable/);

  assert.deepEqual(calls, ['app:repos.getCommit', 'owner:repos.getCommit', 'owner:repos.getCommit']);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 1 });
});

test('without an App client the router is the owner withRetry itself', async () => {
  const ownerWithRetry = (fn) => fn('owner');
  const router = createAppReadRouter({ ownerWithRetry, appClient: null });
  assert.equal(router.withRetry, ownerWithRetry);
  assert.match(formatAppReadStats(router.stats), /off/);
});

test('the summary line reports App answers, owner-only callbacks and fallbacks', () => {
  const line = formatAppReadStats({ app: 5, owner_only: 2, fallback: 1, fallback_reasons: { 403: 1 } });
  assert.match(line, /5 read callbacks answered by the Workflows App; 2 owner-only callbacks; 1 App fallbacks to OWNER_PR_PAT \(403=1\)/);
});

test('a rate limit without retry-after still pauses App reads', async (t) => {
  const start = Date.parse('2026-12-12T12:00:00Z');
  t.mock.timers.enable({ apis: ['Date'], now: start });
  const calls = [];
  const app = fakeClient('app', calls);
  const owner = fakeClient('owner', calls);
  const ownerWithRetry = t.mock.fn((fn) => fn(owner));
  const originalGetCommit = app.rest.repos.getCommit;
  const rateLimitedUntil = start + 60_000;
  const rateLimited = (endpoint) => async (params) => {
    const result = await endpoint(params);
    if (Date.now() < rateLimitedUntil) {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 429,
        response: { headers: {} },
      });
    }
    return result;
  };
  t.mock.method(app.rest.repos, 'getCommit', rateLimited(originalGetCommit));
  const router = createAppReadRouter({ ownerWithRetry, appClient: app });
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });

  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(start + 1);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(start + 59_999);
  assert.equal((await router.withRetry(read)).data.via, 'owner');

  assert.equal(calls.filter((call) => call.startsWith('app:')).length, 1);
  assert.deepEqual(calls, [
    'app:repos.getCommit',
    'owner:repos.getCommit',
    'owner:repos.getCommit',
    'owner:repos.getCommit',
  ]);
  assert.equal(ownerWithRetry.mock.callCount(), 3);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 2 });

  t.mock.timers.setTime(start + 60_000);
  assert.equal((await router.withRetry(read)).data.via, 'app');
  assert.equal(calls.at(-1), 'app:repos.getCommit');
  assert.equal(router.stats.app, 1);
});

test('an ordinary 403 starts no pause', async (t) => {
  const start = Date.parse('2026-12-12T12:00:00Z');
  t.mock.timers.enable({ apis: ['Date'], now: start });
  const calls = [];
  const app = fakeClient('app', calls);
  const owner = fakeClient('owner', calls);
  const originalGetCommit = app.rest.repos.getCommit;
  t.mock.method(app.rest.repos, 'getCommit', async (params) => {
    await originalGetCommit(params);
    throw Object.assign(new Error('Forbidden'), {
      status: 403,
      response: {
        headers: {
          'x-ratelimit-remaining': '4999',
          'x-ratelimit-reset': String(Math.floor(start / 1000) + 120),
        },
      },
    });
  });
  const router = createAppReadRouter({ ownerWithRetry: (fn) => fn(owner), appClient: app });
  const forbiddenRead = (client) => client.rest.repos.getCommit({ ref: 'abc' });
  const allowedRead = (client) => client.rest.pulls.list({});

  assert.equal((await router.withRetry(forbiddenRead)).data.via, 'owner');
  assert.equal((await router.withRetry(allowedRead)).data.via, 'app');
  assert.equal((await router.withRetry(forbiddenRead)).data.via, 'owner');

  assert.deepEqual(calls, [
    'app:repos.getCommit',
    'owner:repos.getCommit',
    'app:pulls.list',
    'app:repos.getCommit',
    'owner:repos.getCommit',
  ]);
  assert.equal(router.stats.app, 1);
  assert.deepEqual(router.stats.fallback_reasons, { 403: 2 });
});

test('a rate limit without retry-after pauses until x-ratelimit-reset when present', async (t) => {
  const start = Date.parse('2026-12-12T12:00:00Z');
  t.mock.timers.enable({ apis: ['Date'], now: start });
  const calls = [];
  const app = fakeClient('app', calls);
  const owner = fakeClient('owner', calls);
  const resetAtMs = start + 120_000;
  const resetEpochSec = String(Math.floor(resetAtMs / 1000));
  const originalGetCommit = app.rest.repos.getCommit;
  t.mock.method(app.rest.repos, 'getCommit', async (params) => {
    const result = await originalGetCommit(params);
    if (Date.now() < resetAtMs) {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 429,
        response: { headers: { 'X-Ratelimit-Reset': resetEpochSec } },
      });
    }
    return result;
  });
  const router = createAppReadRouter({ ownerWithRetry: (fn) => fn(owner), appClient: app });
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });

  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(start + 60_000);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(resetAtMs - 1);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  assert.equal(calls.filter((call) => call.startsWith('app:')).length, 1);
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 2 });

  t.mock.timers.setTime(resetAtMs);
  assert.equal((await router.withRetry(read)).data.via, 'app');

  // Primary rate-limit 403 with x-ratelimit-remaining: 0 also honors x-ratelimit-reset.
  const primaryResetAtMs = resetAtMs + 90_000;
  const originalList = app.rest.pulls.list;
  t.mock.method(app.rest.pulls, 'list', async (params) => {
    const result = await originalList(params);
    if (Date.now() < primaryResetAtMs) {
      throw Object.assign(new Error('API rate limit exceeded'), {
        status: 403,
        response: {
          headers: {
            'x-ratelimit-remaining': '0',
            'x-ratelimit-reset': String(Math.floor(primaryResetAtMs / 1000)),
          },
        },
      });
    }
    return result;
  });
  const listRead = (client) => client.rest.pulls.list({});
  assert.equal((await router.withRetry(listRead)).data.via, 'owner');
  t.mock.timers.setTime(primaryResetAtMs - 1);
  assert.equal((await router.withRetry(listRead)).data.via, 'owner');
  t.mock.timers.setTime(primaryResetAtMs);
  assert.equal((await router.withRetry(listRead)).data.via, 'app');
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, 403: 1, cooldown: 3 });
});

test('a rate limit with unusable retry-after or past x-ratelimit-reset pauses for 60 seconds', async (t) => {
  const start = Date.parse('2026-12-12T12:00:00Z');
  t.mock.timers.enable({ apis: ['Date'], now: start });
  const calls = [];
  const app = fakeClient('app', calls);
  const owner = fakeClient('owner', calls);
  const originalGetCommit = app.rest.repos.getCommit;
  t.mock.method(app.rest.repos, 'getCommit', async (params) => {
    const result = await originalGetCommit(params);
    if (Date.now() < start + 60_000) {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 429,
        response: {
          headers: {
            'retry-after': '0',
            'x-ratelimit-reset': String(Math.floor(start / 1000) - 5),
          },
        },
      });
    }
    return result;
  });
  const router = createAppReadRouter({ ownerWithRetry: (fn) => fn(owner), appClient: app });
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });

  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(start + 59_999);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  assert.deepEqual(calls, [
    'app:repos.getCommit',
    'owner:repos.getCommit',
    'owner:repos.getCommit',
  ]);
  t.mock.timers.setTime(start + 60_000);
  assert.equal((await router.withRetry(read)).data.via, 'app');
  assert.deepEqual(router.stats.fallback_reasons, { 429: 1, cooldown: 1 });
});

test('a secondary-limit 403 without wait headers pauses App reads for 60 seconds', async (t) => {
  const start = Date.parse('2026-12-12T12:00:00Z');
  t.mock.timers.enable({ apis: ['Date'], now: start });
  const calls = [];
  const app = fakeClient('app', calls);
  const owner = fakeClient('owner', calls);
  const originalGetCommit = app.rest.repos.getCommit;
  t.mock.method(app.rest.repos, 'getCommit', async (params) => {
    const result = await originalGetCommit(params);
    if (Date.now() < start + 60_000) {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 403,
        response: { headers: {} },
      });
    }
    return result;
  });
  const router = createAppReadRouter({ ownerWithRetry: (fn) => fn(owner), appClient: app });
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });

  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(start + 59_999);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  assert.equal(calls.filter((call) => call.startsWith('app:')).length, 1);
  assert.deepEqual(calls, [
    'app:repos.getCommit',
    'owner:repos.getCommit',
    'owner:repos.getCommit',
  ]);

  t.mock.timers.setTime(start + 60_000);
  assert.equal((await router.withRetry(read)).data.via, 'app');
  assert.deepEqual(router.stats.fallback_reasons, { 403: 1, cooldown: 1 });
});

test('usable retry-after takes precedence over x-ratelimit-reset while unusable retry-after falls through', async (t) => {
  const start = Date.parse('2026-12-12T12:00:00Z');
  t.mock.timers.enable({ apis: ['Date'], now: start });
  const calls = [];
  const app = fakeClient('app', calls);
  const owner = fakeClient('owner', calls);
  let activeHeaders = {
    'retry-after': '15',
    'x-ratelimit-reset': String(Math.floor((start + 120_000) / 1000)),
  };
  let failUntil = start + 15_000;
  const originalGetCommit = app.rest.repos.getCommit;
  t.mock.method(app.rest.repos, 'getCommit', async (params) => {
    const result = await originalGetCommit(params);
    if (Date.now() < failUntil) {
      throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
        status: 429,
        response: { headers: activeHeaders },
      });
    }
    return result;
  });
  const router = createAppReadRouter({ ownerWithRetry: (fn) => fn(owner), appClient: app });
  const read = (client) => client.rest.repos.getCommit({ ref: 'abc' });

  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(start + 14_999);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(start + 15_000);
  assert.equal((await router.withRetry(read)).data.via, 'app');

  const secondStart = start + 20_000;
  const resetAtMs = secondStart + 90_000;
  t.mock.timers.setTime(secondStart);
  activeHeaders = {
    'retry-after': 'invalid',
    'x-ratelimit-reset': String(Math.floor(resetAtMs / 1000)),
  };
  failUntil = resetAtMs;

  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(secondStart + 60_000);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(resetAtMs - 1);
  assert.equal((await router.withRetry(read)).data.via, 'owner');
  t.mock.timers.setTime(resetAtMs);
  assert.equal((await router.withRetry(read)).data.via, 'app');
  assert.deepEqual(router.stats.fallback_reasons, { 429: 2, cooldown: 3 });
});
