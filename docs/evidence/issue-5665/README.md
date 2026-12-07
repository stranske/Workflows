# Issue 5665: Guard routing-label acceptance evidence

Recorded 2026-12-07 from [issue #5665's acceptance thread](https://github.com/stranske/Workflows/issues/5665#issuecomment-7387177102). The reviewed main revision for this record is `1416f89dd37801ab2aa8d4444720eca37f56c8b8`; [PR #5694](https://github.com/stranske/Workflows/pull/5694) merged as `60d8cb340d16fd8a9b0449b5b09304083128fd6d`. The hosted positive run predates that merge and reports its own workflow revision `2d27c5624c9553852a8d196c2d16f313138a12a1`.

## Hosted positive case

On [PR #5695](https://github.com/stranske/Workflows/pull/5695), a routing-label change at unchanged head `0b106a7223417aba0ff13e4567e56e50578ef958` produced the [Agents Keepalive Loop event run 47160395436](https://github.com/stranske/Workflows/actions/runs/47160395436). The subsequent ordinary [Health 45 Guard run 47160600933](https://github.com/stranske/Workflows/actions/runs/47160600933), specifically its [publication job](https://github.com/stranske/Workflows/actions/runs/47160600933/job/144468606530), recorded that wakeup and published commit status `60582247141`: context `Health 45 Agents Guard / guard`, state `success`, and policy SHA-256 `23cbdc1a22724540970e16fe39fd3c510fe3593ee9c4a0123a51b479d729541b`. The status description and publication log agree on the fingerprint. The source acceptance comment links both runs and identifies the same unchanged head.

## Controls and limits

- On PR #5667 at head `4a6cb7b7`, removing the routing label produced a stale-policy failure. Reapplying it produced a successful protected-file evaluation on the same head. The paired target-event runs had zero jobs. [Stale status](https://github.com/stranske/Workflows/actions/runs/47060789906), [fresh evaluation](https://github.com/stranske/Workflows/actions/runs/47060949774), [denied target event](https://github.com/stranske/Workflows/actions/runs/47060954720), [issue comment](https://github.com/stranske/Workflows/issues/5665#issuecomment-7372608157).
- On a superseded head of PR #5678, the read-only evaluation failed and GitHub skipped the status publisher. A separate read-only evaluation of PR #5630 succeeded without changing the commit statuses. [Superseded-head control](https://github.com/stranske/Workflows/actions/runs/47122915745/job/144311407857), [exact-head evaluator](https://github.com/stranske/Workflows/actions/runs/47122620117/job/144310366000), [issue comment](https://github.com/stranske/Workflows/issues/5665#issuecomment-7383353834).
- The local-only tests in [agents-guard.test.js](../../../.github/scripts/__tests__/agents-guard.test.js) cover protected-file removal without a success receipt, superseded heads and mid-flight head drift. The local-only tests in [agents-guard-routing-wakeup.test.js](../../../.github/scripts/__tests__/agents-guard-routing-wakeup.test.js) reject a moved PR association and changed head before publication.

## Local validation

The following command exited with code `0` on 2026-12-07. All 44 Node tests and 846 pytest tests passed.

```sh
node --test .github/scripts/__tests__/agents-guard.test.js .github/scripts/__tests__/agents-guard-routing-wakeup.test.js && /opt/anaconda3/bin/python3 -m pytest tests/workflows/test_agents_guard.py tests/workflows/test_agents_guard_publication.py tests/workflows/test_agents_guard_fork_status_publication.py tests/workflows/test_agents_guard_registry_enabled.py -q -o asyncio_default_fixture_loop_scope=function
```
