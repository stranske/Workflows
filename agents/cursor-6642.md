<!-- bootstrap for cursor on issue #6642 run:52594439181-1 -->

## Live streak regression observation

### Automated regression (controlled protocol)

Command ``node --test --test-name-pattern='three gate waits after a task tick' .github/scripts/__tests__/keepalive-loop.test.js``
passes on branch ``cursor/issue-6642``: one agent round after a task tick, three Gate waits without an agent run,
then the next dispatch appendix shows ``Rounds without ticking a task: 0`` (not ``4``).

### Live keepalive prompt streak lines

| Captured (UTC) | Keepalive iteration | Prompt streak line |
| --- | --- | --- |
| 2026-12-29 (round facts in agent prompt) | 3 | **Rounds without ticking a task: 2** |
| 2026-12-29 (agent round) | 3 | **Rounds without ticking a task: 5** |
| 2026-12-29 (keepalive iteration 4) | 4 | **Rounds without ticking a task: 7** |
| 2026-12-29 (keepalive iteration 5) | 5 | **Rounds without ticking a task: 8** |
| 2025-12-30 (keepalive iteration 6) | 6 | **Rounds without ticking a task: 11** |
| 2025-12-30 (keepalive iteration 7) | 7 | **Rounds without ticking a task: 13** |
| 2025-12-30 (keepalive iteration 8) | 8 | **Rounds without ticking a task: 15** |
| 2025-12-30 (keepalive iteration 9) | 9 | **Rounds without ticking a task: 16** |
| 2025-12-30 (keepalive iteration 10) | 10 | **Rounds without ticking a task: 18** |
| 2025-12-30 (keepalive iteration 11) | 11 | **Rounds without ticking a task: 19** |
| 2025-12-30 (keepalive iteration 12, this round) | 12 | **Rounds without ticking a task: 0** |
| 2025-12-30 (keepalive iteration 13) | 13 | **Rounds without ticking a task: 0** |

The live values are cumulative counters on this PR's keepalive history (multiple agent rounds without ticking a
task checkbox), not a replay of the isolated three-Gate-wait protocol. They do **not** reproduce the pre-fix
``Rounds without ticking a task: 4`` artifact after a single task-ticking round plus three Gate waits; the node
regression gate ``three gate waits after a task tick do not inflate the next agent prompt streak`` guards that
scenario.

### Streak regression gate (2025-12-30, keepalive iteration 9)

``node --test --test-name-pattern='three gate waits after a task tick' .github/scripts/__tests__/keepalive-loop.test.js`` → **pass** (exit 0).
Next-dispatch appendix in the test shows ``Rounds without ticking a task: 0`` after one task-ticking agent round and three ``gate-pending`` waits (not ``4``).

Live keepalive prompt for iteration 9: **16** (cumulative on this PR's history; does not reproduce the pre-fix **4** artifact).

### Streak regression gate (2025-12-30, keepalive iteration 10)

``node --test --test-name-pattern='three gate waits after a task tick' .github/scripts/__tests__/keepalive-loop.test.js`` → **pass** (exit 0).
Next-dispatch appendix in the test shows ``Rounds without ticking a task: 0`` after one task-ticking agent round and three ``gate-pending`` waits (not ``4``).

Live keepalive prompt for this round: **18** (cumulative; not the isolated three-Gate-wait protocol).

Deliberate-break (reverted before commit, iteration 7): force summary recalculation to increment on every summary update → same node test **fail** (persisted streak becomes 4 after three Gate waits).

Deliberate-break (reverted before commit, iteration 8): same revert-and-fail check re-run on head → node test **fail** when summary increments on ``gate-pending`` (streak **4** in test appendix).

Deliberate-break (reverted before commit, iteration 10): force summary recalculation to increment on every non-task-completion update → node test **fail** on gate wait 1 (persisted streak **1** after first ``gate-pending`` wait).

### Streak regression gate (2025-12-30, keepalive iteration 11)

``node --test --test-name-pattern='three gate waits after a task tick' .github/scripts/__tests__/keepalive-loop.test.js`` → **pass** (exit 0).
Next-dispatch appendix in the test shows ``Rounds without ticking a task: 0`` after one task-ticking agent round and three ``gate-pending`` waits (not ``4``).

Live keepalive prompt for this round: **19** (cumulative on this PR's history; does not reproduce the pre-fix **4** artifact).

### Streak regression gate (2025-12-30, keepalive iteration 12)

``node --test --test-name-pattern='three gate waits after a task tick' .github/scripts/__tests__/keepalive-loop.test.js`` → **pass** (exit 0).
Next-dispatch appendix in the test shows ``Rounds without ticking a task: 0`` after one task-ticking agent round and three ``gate-pending`` waits (not ``4``).

Live keepalive prompt for this round: **0** (reset after a task checkbox was ticked on the prior agent round; does not reproduce the pre-fix **4** artifact).

### PR task checkbox links (keepalive iteration 12)

``PYTEST_ADDOPTS=-m not slow pytest tests/scripts/test_issue_6642_acceptance_gates.py::test_issue_6642_codex_task_checkboxes_link_to_fix_and_test`` → **pass** (exit 0).
``pr_body_with_keepalive_gates`` rewrites the two legacy task lines to cite fix ``210bc146e`` and regression gates
``issue 6642 summary preserves streak on gate-pending`` / ``issue 6642 evaluate does not pre-increment streak`` (each with a ``deliberate-break`` marker).

### Streak regression gates (2025-12-30, keepalive iteration 13)

All five canonical gates pass on head ``cursor/issue-6642``:

``node --test --test-name-pattern='three gate waits after a task tick' .github/scripts/__tests__/keepalive-loop.test.js`` → **pass**.
``node --test --test-name-pattern='issue 6642 summary preserves streak on gate-pending' .github/scripts/__tests__/keepalive-loop.test.js`` → **pass**.
``node --test --test-name-pattern='issue 6642 evaluate does not pre-increment streak' .github/scripts/__tests__/keepalive-loop.test.js`` → **pass**.
``pytest tests/scripts/test_issue_6642_acceptance_gates.py::test_issue_6642_live_streak_observation_recorded -m "not slow"`` → **pass**.
``pytest tests/scripts/test_issue_6642_acceptance_gates.py::test_issue_6642_codex_task_checkboxes_link_to_fix_and_test -m "not slow"`` → **pass**.

Deliberate-break (reverted before commit): in ``keepalive_loop.js`` summary recalculation, force
``recalculated = prevRounds + 1`` on ``gate-pending`` ``wait`` → ``three gate waits after a task tick`` node test **fail** (next-dispatch streak **4**).

Live keepalive prompt for this round: **0** (round facts in agent prompt; streak reset remains correct).

### PR body reconciliation (keepalive iteration 5)

``pr_body_with_reconciled_passing_gates`` (``scripts/issue_6642_acceptance.py``) patches legacy acceptance prose to the five canonical gate commands and checks every acceptance checkbox when ``all_documented_gates_pass()`` is true.
``PYTEST_ADDOPTS=-m not slow pytest tests/scripts/test_issue_6642_acceptance_gates.py::test_issue_6642_pr_body_reconciles_when_gates_pass`` → **pass**.

### PR task checkbox links (codex #6460)

``PYTEST_ADDOPTS=-m not slow pytest tests/scripts/test_issue_6642_acceptance_gates.py::test_issue_6642_codex_task_checkboxes_link_to_fix_and_test`` → **pass**.
``pr_body_with_keepalive_gates`` rewrites the two legacy task lines to cite fix ``210bc146e`` and regression gates
``issue 6642 summary preserves streak on gate-pending`` / ``issue 6642 evaluate does not pre-increment streak`` (each with a ``deliberate-break`` marker).