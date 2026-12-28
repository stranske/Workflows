"""Issue #6540 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX.
Name runnable ``pytest`` commands in the PR acceptance section so rounds do not
record ``0/0`` gates.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_6540_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
- [ ] `pytest tests/workflows/test_renovate_fleet_policy.py::test_action_digests_do_not_wait_for_a_release_age -m "not slow"` passes: digests and pins of GitHub Actions have no release age, and `minor` and `patch` still have 3 days.
- [ ] `pytest tests/workflows/test_renovate_fleet_policy.py::test_deliberate_break_github_actions_digest_without_null_fails_release_age_policy -m "not slow"` covers the deliberate-break: removing `minimumReleaseAge: null` from the digest/pin rule fails the release-age policy check again.
- [ ] `pytest tests/workflows/test_renovate_fleet_policy.py::test_vulnerability_alerts_bypass_routine_intake_delays -m "not slow"` still passes.
- [ ] After the merge, the next grouped GitHub Actions update in Orchestrator has no `renovate/stability-days` status that is `pending`.
"""

PRIMARY_GATE = (
    "pytest tests/workflows/test_renovate_fleet_policy.py::"
    'test_action_digests_do_not_wait_for_a_release_age -m "not slow"'
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/workflows/test_renovate_fleet_policy.py::"
    "test_deliberate_break_github_actions_digest_without_null_fails_release_age_policy "
    '-m "not slow"'
)
VULNERABILITY_GATE = (
    "pytest tests/workflows/test_renovate_fleet_policy.py::"
    'test_vulnerability_alerts_bypass_routine_intake_delays -m "not slow"'
)


def test_issue_6540_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6540_ACCEPTANCE_CRITERIA) == [
        Command(0, PRIMARY_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, VULNERABILITY_GATE),
    ]


def test_issue_6540_acceptance_ignores_bare_node_id_backticks() -> None:
    """Regression: node-id-only backticks are not deterministic gates."""
    bare = """
## Acceptance Criteria
- [ ] `tests/workflows/test_renovate_fleet_policy.py::test_action_digests_do_not_wait_for_a_release_age` passes.
- [ ] The same test FAILS when the `null` is removed again.
"""
    assert extract_commands(bare) == []
