# Issue #5752 — trip-planner maint-68 refresh verification

## Verified disposition (2026-12-05)

Workflows **main** at `47a8a89659695a0281f9beca207001ec532da4ee` (#5744) contains the named-except tuple Black fixes. **Maint 68** run [47554221457](https://github.com/stranske/Workflows/actions/runs/47554221457) refreshed `stranske/trip-planner` from that source (`scope_head_sha=47a8a89659695a0281f9beca207001ec532da4ee`, conclusion **success**).

`stranske/trip-planner` PR [#2098](https://github.com/stranske/trip-planner/pull/2098) (`sync/workflows-candidate`) **sealed head** `7e91ed5ba44f17a082f0a896b22d3c9f3be69a05` ships Workflows source `47a8a89659695a0281f9beca207001ec532da4ee`. Gate run [47554408098](https://github.com/stranske/trip-planner/actions/runs/47554408098) on that exact head reports job **Python CI / python 3.15** → **success**.

Structured fields: `consumer-refresh-verification.json`.

## Local Python 3.15.2 transcript (sealed head)

Isolated checkout of trip-planner #2098 at `7e91ed5ba44f17a082f0a896b22d3c9f3be69a05` with its `.venv` (Python 3.15.2):

```text
$ git rev-parse HEAD
7e91ed5ba44f17a082f0a896b22d3c9f3be69a05
exit=0
$ python --version
Python 3.15.2
exit=0
$ python -m pytest -q tests/test_ci_python_standard.py::test_black_format_matches_pre_commit_gate
1 passed
exit=0
$ PATH=".venv/bin:$PATH" make test
E               subprocess.CalledProcessError: Command ['npm', 'install', '--no-save', '--ignore-scripts', 'lru-cache@10.4.3'] returned non-zero exit status 1.
FAILED tests/scripts/test_issue_2105_fetch_pr_context_deps.py::test_setup_api_client_install_step_adds_minimatch_when_octokit_cached
===== 1 failed, 3298 passed, 6 skipped ======
make: *** [test] Error 1
exit=2
```

The cached-Octokit regression failed during setup (npm `lru-cache@10.4.3` install exit 1) before minimatch assertions ran. **Follow-up:** `make test` exit 0 on that head remains open (Refs #5752).

## Workflows PR regression (this repo)

```text
$ python3 -m pytest -p no:cov tests/test_ci_python_standard.py::test_black_format_matches_pre_commit_gate
1 passed
exit=0
```

## Historical observation — stale head before maint-68 refresh

Before run **47554221457**, PR #2098 head was `c6c8373785c99d26e72114472b9c6d4789ef7d62` (Workflows source `95ea93dce6a27231e1e11a0f05be8822681cf8a2`, pre-#5744). Trip-planner CI run [47481794669](https://github.com/stranske/trip-planner/actions/runs/47481794669) reported **Python CI / python 3.15** → **failure**. Keepalive rounds 2–12 (2026-12-05) repeatedly recorded that unchanged stale head; dispatched agents could not start maint-68 (gh guard exit **77**) until sync-core / canary run **47554221457** applied the post-fix shipment.