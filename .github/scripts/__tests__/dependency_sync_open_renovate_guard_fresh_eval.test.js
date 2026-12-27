const {
  GUARD_CONTEXT,
  FRESH_EVAL_MARKER,
  isRenovatePull,
  guardFreshEvalFailure,
} = require('../dependency_sync_open_renovate_guard_fresh_eval.js');

describe('Renovate guard fresh-eval helpers', () => {
  describe('constants', () => {
    test('GUARD_CONTEXT is the guard commit status context', () => {
      expect(GUARD_CONTEXT).toBe('Health 45 Agents Guard / guard');
    });

    test('FRESH_EVAL_MARKER is the policy-changed message', () => {
      expect(FRESH_EVAL_MARKER).toBe('fresh evaluation required');
    });
  });

  describe('isRenovatePull', () => {
    test('returns true for renovate[bot] user login', () => {
      expect(isRenovatePull({ user: { login: 'renovate[bot]' } })).toBe(true);
    });

    test('returns true for app/renovate user login', () => {
      expect(isRenovatePull({ user: { login: 'app/renovate' } })).toBe(true);
    });

    test('returns true for renovate/ branch prefix', () => {
      expect(isRenovatePull({ head: { ref: 'renovate/patch-deps' } })).toBe(true);
    });

    test('returns false for dependabot[bot]', () => {
      expect(isRenovatePull({ user: { login: 'dependabot[bot]' } })).toBe(false);
    });

    test('returns false for a non-renovate PR', () => {
      expect(isRenovatePull({ user: { login: 'someuser' }, head: { ref: 'fix/stuff' } })).toBe(false);
    });

    test('returns false for null-ish input', () => {
      expect(isRenovatePull(null)).toBe(false);
      expect(isRenovatePull(undefined)).toBe(false);
    });
  });

  describe('guardFreshEvalFailure', () => {
    test('returns the description when context, state, and marker match', () => {
      const statuses = [
        {
          context: 'Health 45 Agents Guard / guard',
          state: 'failure',
          description: '[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.',
        },
      ];
      expect(guardFreshEvalFailure(statuses)).toBe(
        '[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.'
      );
    });

    test('returns null when context does not match', () => {
      const statuses = [
        { context: 'ci/other-check', state: 'failure', description: 'fresh evaluation required' },
      ];
      expect(guardFreshEvalFailure(statuses)).toBeNull();
    });

    test('returns null when state is not failure', () => {
      const statuses = [
        {
          context: 'Health 45 Agents Guard / guard',
          state: 'success',
          description: 'fresh evaluation required',
        },
      ];
      expect(guardFreshEvalFailure(statuses)).toBeNull();
    });

    test('returns null when description does not contain marker', () => {
      const statuses = [
        {
          context: 'Health 45 Agents Guard / guard',
          state: 'failure',
          description: 'some other error',
        },
      ];
      expect(guardFreshEvalFailure(statuses)).toBeNull();
    });

    test('returns null for empty array', () => {
      expect(guardFreshEvalFailure([])).toBeNull();
    });

    test('returns null for non-array', () => {
      expect(guardFreshEvalFailure(null)).toBeNull();
      expect(guardFreshEvalFailure(undefined)).toBeNull();
    });

    test('ignores unrelated statuses and returns the matching one', () => {
      const statuses = [
        { context: 'ci/other', state: 'failure', description: 'some error' },
        {
          context: 'Health 45 Agents Guard / guard',
          state: 'failure',
          description: '[guard-pr:456] Health 45 Agents Guard policy changed; fresh evaluation required.',
        },
        { context: 'Health 45 Agents Guard / guard', state: 'success', description: 'passed' },
      ];
      expect(guardFreshEvalFailure(statuses)).toBe(
        '[guard-pr:456] Health 45 Agents Guard policy changed; fresh evaluation required.'
      );
    });
  });
});
