<!-- bootstrap for cursor on issue #6642 run:52594439181-1 -->

## Live streak regression observation

Keepalive round facts injected into the agent prompt (2026-12-29): **Rounds without ticking a task: 2**
after one completed iteration. Full live protocol (one task-ticking agent round, then three Gate waits
with no agent run, then capture the next prompt streak line) is still in flight on this PR; the
automated regression gate `three gate waits after a task tick do not inflate the next agent prompt
streak` records an expected prompt line of `Rounds without ticking a task: 0` (not `4`).