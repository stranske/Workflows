'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  REVIEW_PUBLISHER,
  hasExistingReviewForHead,
  USER_REVIEW_MARKER,
  headMarker,
  modelMarker,
  postUserReview,
} = require('../post_user_review');

function createMockGithub({
  reviews = [],
  reviewComments = [],
  issueComments = [],
} = {}) {
  const createdReviews = [];
  const createdComments = [];

  const rest = {
    pulls: {
      listReviews: async () => ({ data: reviews }),
      listReviewComments: async () => ({ data: reviewComments }),
      createReview: async (params) => {
        createdReviews.push(params);
        return { data: { id: 100 + createdReviews.length } };
      },
    },
    issues: {
      listComments: async () => ({ data: issueComments }),
      createComment: async (params) => {
        createdComments.push(params);
        return { data: { id: 200 + createdComments.length } };
      },
    },
  };

  const github = {
    rest,
    paginate: async (method, params) => {
      const response = await method(params);
      return response.data;
    },
  };

  return { github, createdReviews, createdComments };
}

const SAMPLE_FILES = [
  {
    filename: 'src/calculator.py',
    patch: [
      '@@ -8,4 +8,6 @@ def divide(a, b):',
      '     if a is None:',
      '         return 0',
      '+    if b == 0:',
      '+        return a / b',
      '     return a / b',
      '@@ -38,3 +40,5 @@ def parse_amount(raw):',
      '     text = raw.strip()',
      '+    if text.startswith("$"):',
      '+        text = text[1:]',
      '     return float(text)',
    ].join('\n'),
  },
];

test('posts one review with one marked thread per point for two points', async () => {
  const { github, createdReviews, createdComments } = createMockGithub();
  const logs = [];
  const rawOutput = JSON.stringify({
    points: [
      {
        path: 'src/calculator.py',
        line: 11,
        input: 'divide(10, 0)',
        outcome: 'Raises ZeroDivisionError instead of returning a safe error.',
        rule: 'Explicit zero-divisor guard must not divide by zero.',
      },
      {
        path: 'src/calculator.py',
        line: 42,
        input: 'parse_amount("$1,250.00")',
        outcome: 'Raises ValueError because commas are not stripped before float().',
        rule: 'Currency parser must accept formatted amounts or return a validation error.',
      },
    ],
  });

  const result = await postUserReview({
    github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 77,
    headSha: 'abc1234',
    rawOutput,
    files: SAMPLE_FILES,
    log: (msg) => logs.push(msg),
  });

  assert.equal(result.posted, true);
  assert.equal(result.kind, 'review');
  assert.equal(result.pointCount, 2);
  assert.equal(createdComments.length, 0);
  assert.equal(createdReviews.length, 1);

  const review = createdReviews[0];
  assert.equal(review.pull_number, 77);
  assert.equal(review.commit_id, 'abc1234');
  assert.equal(review.event, 'COMMENT');
  assert.equal(review.comments.length, 2);

  assert.equal(review.comments[0].path, 'src/calculator.py');
  assert.equal(review.comments[0].line, 11);
  assert.equal(review.comments[0].side, 'RIGHT');
  assert.ok(review.comments[0].body.includes(USER_REVIEW_MARKER));
  assert.ok(review.comments[0].body.includes('src/calculator.py:11'));
  assert.ok(review.comments[0].body.includes('divide(10, 0)'));

  assert.equal(review.comments[1].path, 'src/calculator.py');
  assert.equal(review.comments[1].line, 42);
  assert.ok(review.comments[1].body.includes(USER_REVIEW_MARKER));
  assert.ok(review.comments[1].body.includes('src/calculator.py:42'));
});

test('posts one No problems found comment when there are no points', async () => {
  const { github, createdReviews, createdComments } = createMockGithub();
  const logs = [];

  const result = await postUserReview({
    github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 88,
    headSha: 'def5678',
    rawOutput: JSON.stringify({ points: [] }),
    files: SAMPLE_FILES,
    log: (msg) => logs.push(msg),
  });

  assert.equal(result.posted, true);
  assert.equal(result.kind, 'comment');
  assert.equal(result.pointCount, 0);
  assert.equal(createdReviews.length, 0);
  assert.equal(createdComments.length, 1);
  assert.equal(createdComments[0].issue_number, 88);
  assert.ok(createdComments[0].body.startsWith('No problems found.'));
  assert.ok(createdComments[0].body.includes(USER_REVIEW_MARKER));
  assert.ok(createdComments[0].body.includes(headMarker('def5678')));
});

test('posts nothing and prints a reason when JSON is malformed', async () => {
  for (const badPayload of [
    '{not valid json',
    JSON.stringify({ points: 'not-an-array' }),
    JSON.stringify({ points: [{ path: 'src/calculator.py', line: 0, input: 'x', outcome: 'y', rule: 'z' }] }),
  ]) {
    const { github, createdReviews, createdComments } = createMockGithub();
    const logs = [];

    const result = await postUserReview({
      github,
      owner: 'stranske',
      repo: 'example',
      pullNumber: 99,
      headSha: 'bad0001',
      rawOutput: badPayload,
      files: SAMPLE_FILES,
      log: (msg) => logs.push(msg),
    });

    assert.equal(result.posted, false);
    assert.equal(result.reason, 'malformed_json');
    assert.equal(createdReviews.length, 0);
    assert.equal(createdComments.length, 0);
    assert.ok(logs.some((line) => /malformed json/i.test(line)), `Expected printed reason, got: ${logs}`);
  }
});

test('maps a line outside the diff to the nearest changed line of that file', async () => {
  const { github, createdReviews } = createMockGithub();
  const rawOutput = JSON.stringify({
    points: [
      {
        path: 'src/calculator.py',
        line: 100,
        input: 'parse_amount("")',
        outcome: 'Crashes with ValueError on empty input.',
        rule: 'Empty input must be rejected gracefully.',
      },
    ],
  });

  const result = await postUserReview({
    github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 101,
    headSha: 'feed123',
    rawOutput,
    files: SAMPLE_FILES,
    log: () => {},
  });

  assert.equal(result.posted, true);
  assert.equal(createdReviews.length, 1);
  assert.equal(createdReviews[0].comments.length, 1);
  // Changed (+) lines in SAMPLE_FILES are 10, 11, 41, 42 -> nearest to 100 is 42.
  assert.equal(createdReviews[0].comments[0].line, 42);
  assert.ok(createdReviews[0].comments[0].body.includes('src/calculator.py:100'));
  assert.ok(createdReviews[0].comments[0].body.includes('nearest changed line in diff: 42'));
});

test('posts nothing on a second run for the same head commit', async () => {
  const existingReviewCase = createMockGithub({
    reviews: [
      {
        commit_id: 'samehead1',
        body: `User review found 1 point.\n\n${USER_REVIEW_MARKER}\n${headMarker('samehead1')}`,
        user: { login: REVIEW_PUBLISHER },
      },
    ],
  });
  const logsA = [];
  const resA = await postUserReview({
    github: existingReviewCase.github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 105,
    headSha: 'samehead1',
    rawOutput: JSON.stringify({
      points: [
        {
          path: 'src/calculator.py',
          line: 11,
          input: 'divide(1, 0)',
          outcome: 'ZeroDivisionError',
          rule: 'Guard divisor',
        },
      ],
    }),
    files: SAMPLE_FILES,
    log: (msg) => logsA.push(msg),
  });

  assert.equal(resA.posted, false);
  assert.equal(resA.reason, 'already_reviewed');
  assert.equal(existingReviewCase.createdReviews.length, 0);
  assert.equal(existingReviewCase.createdComments.length, 0);
  assert.ok(logsA.some((line) => line.includes('samehead1')));

  const existingCommentCase = createMockGithub({
    issueComments: [
      {
        body: `No problems found.\n\n${USER_REVIEW_MARKER}\n${headMarker('samehead2')}`,
        user: { login: REVIEW_PUBLISHER },
      },
    ],
  });
  const resB = await postUserReview({
    github: existingCommentCase.github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 106,
    headSha: 'samehead2',
    rawOutput: JSON.stringify({ points: [] }),
    files: SAMPLE_FILES,
    log: () => {},
  });

  assert.equal(resB.posted, false);
  assert.equal(resB.reason, 'already_reviewed');
  assert.equal(existingCommentCase.createdReviews.length, 0);
  assert.equal(existingCommentCase.createdComments.length, 0);
});

test('markers posted by another account do not count as a completed review', async () => {
  const body = `No problems found.\n\n${USER_REVIEW_MARKER}\n${headMarker('head3')}`;
  const surfaces = ['reviews', 'reviewComments', 'issueComments'];
  const seen = async (surface, login) => {
    const entry = { body, commit_id: 'head3', user: { login } };
    const list = (name) => async () => ({ data: name === surface ? [entry] : [] });
    return hasExistingReviewForHead({
      github: {
        rest: {
          pulls: {
            listReviews: list('reviews'),
            listReviewComments: list('reviewComments'),
          },
          issues: { listComments: list('issueComments') },
        },
      },
      core: { info() {}, warning() {}, debug() {} },
      owner: 'o',
      repo: 'r',
      pullNumber: 1,
      headSha: 'head3',
    });
  };
  for (const surface of surfaces) {
    assert.equal(await seen(surface, 'someone-else'), false, `${surface}: forged marker`);
    assert.equal(await seen(surface, REVIEW_PUBLISHER), true, `${surface}: published marker`);
  }
});

test('emits user-review-model marker when reviewModel is set and omits it when unset', async () => {
  assert.equal(modelMarker('claude-opus-5-5'), '<!-- user-review-model:claude-opus-5-5 -->');
  assert.equal(modelMarker('  claude-opus-5-5  '), '<!-- user-review-model:claude-opus-5-5 -->');
  assert.equal(modelMarker(''), '');
  assert.equal(modelMarker('   '), '');
  assert.equal(modelMarker(undefined), '');

  const pointPayload = JSON.stringify({
    points: [
      {
        path: 'src/calculator.py',
        line: 11,
        input: 'divide(10, 0)',
        outcome: 'Raises ZeroDivisionError instead of returning a safe error.',
        rule: 'Explicit zero-divisor guard must not divide by zero.',
      },
    ],
  });

  // Review with points + reviewModel set
  const withModelReview = createMockGithub();
  await postUserReview({
    github: withModelReview.github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 120,
    headSha: 'modsha1',
    rawOutput: pointPayload,
    reviewModel: 'claude-opus-5-5',
    files: SAMPLE_FILES,
    log: () => {},
  });
  assert.equal(withModelReview.createdReviews.length, 1);
  assert.ok(
    withModelReview.createdReviews[0].body.includes('<!-- user-review-model:claude-opus-5-5 -->'),
  );

  // No-problems comment + reviewModel set
  const withModelComment = createMockGithub();
  await postUserReview({
    github: withModelComment.github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 121,
    headSha: 'modsha2',
    rawOutput: JSON.stringify({ points: [] }),
    reviewModel: 'claude-opus-5-5',
    files: SAMPLE_FILES,
    log: () => {},
  });
  assert.equal(withModelComment.createdComments.length, 1);
  assert.ok(
    withModelComment.createdComments[0].body.includes('<!-- user-review-model:claude-opus-5-5 -->'),
  );

  // Review and comment without reviewModel must not emit a model marker
  const withoutModelReview = createMockGithub();
  await postUserReview({
    github: withoutModelReview.github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 122,
    headSha: 'modsha3',
    rawOutput: pointPayload,
    files: SAMPLE_FILES,
    log: () => {},
  });
  assert.equal(withoutModelReview.createdReviews.length, 1);
  assert.equal(
    withoutModelReview.createdReviews[0].body.includes('<!-- user-review-model:'),
    false,
  );

  const withoutModelComment = createMockGithub();
  await postUserReview({
    github: withoutModelComment.github,
    owner: 'stranske',
    repo: 'example',
    pullNumber: 123,
    headSha: 'modsha4',
    rawOutput: JSON.stringify({ points: [] }),
    reviewModel: '   ',
    files: SAMPLE_FILES,
    log: () => {},
  });
  assert.equal(withoutModelComment.createdComments.length, 1);
  assert.equal(
    withoutModelComment.createdComments[0].body.includes('<!-- user-review-model:'),
    false,
  );
});
