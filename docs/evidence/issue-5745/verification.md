# Trip-planner sync repair verification

Checked December 5, 2026 for Workflows #5745 and #5746.

## Interpreter selection

On [trip-planner candidate `c6c8373785c99d26e72114472b9c6d4789ef7d62`](https://github.com/stranske/trip-planner/commit/c6c8373785c99d26e72114472b9c6d4789ef7d62), the Makefile's `test` target invokes `python -m pytest` through `PATH`. The repository's `.python-version` selects 3.15 and its `pyproject.toml` requires `>=3.15,<3.16`.

| Input | Interpreter | Observed result |
| --- | --- | --- |
| Compile the exact committed bytes of `trip_planner/app/services/auth.py` | CPython 3.12.2 at `/opt/anaconda3/bin/python3` | Exit 1 at line 71 with `SyntaxError: multiple exception types must be parenthesized` |
| Compile the same committed bytes | CPython 3.15.2 in the checkout-created virtual environment | Exit 0 |
| Run `PYTEST_ADDOPTS='tests/app/test_auth.py' make test` from a clean detached checkout of the original candidate, with that virtual environment first on `PATH` | CPython 3.15.2 | Exit 0, all five auth tests passed |

Selecting the 3.15 virtual environment for `make` resolves the reproduced local parser failure. The historical failing invocation did not record its interpreter. The focused test applies to the original candidate and leaves the regenerated-head `make test` criterion pending.

## Shipment and remaining acceptance evidence

[Workflows #5744](https://github.com/stranske/Workflows/pull/5744) landed the formatter corrections at `47a8a89659695a0281f9beca207001ec532da4ee`. [Trip-planner #2098](https://github.com/stranske/trip-planner/pull/2098) still exposed `c6c8373785c99d26e72114472b9c6d4789ef7d62` and failing Python 3.15 jobs in [CI](https://github.com/stranske/trip-planner/actions/runs/47481794669/job/145554289979) and [Gate](https://github.com/stranske/trip-planner/actions/runs/47481794661/job/145554693874). The sync-core target record still named that same head.

The dispatched-agent GitHub guard refused the targeted Maint 68 dispatch before launch (exit 77). The production schedule or sync-core owns regeneration. Once Maint 68 refreshes the stable candidate, record the new PR head, the matching `headSha` and successful `Python CI / python 3.15` job, the local `make test` result and interpreter at that head, and the first completed sync-core classification for that head. The regenerated-head evidence is pending.

### December 5 readback at 12:46 UTC

`gh run list -R stranske/Workflows -w maint-68-sync-consumer-repos.yml --created '>=2026-12-05T12:16:26Z' --json databaseId,headSha,status,conclusion` returned an empty list. The latest [Maint 68 run](https://github.com/stranske/Workflows/actions/runs/47481630019) used source `95ea93dce6a27231e1e11a0f05be8822681cf8a2` and started before #5744 merged.

`gh pr view 2098 -R stranske/trip-planner --json headRefOid,statusCheckRollup` and `gh run view <run-id> -R stranske/trip-planner --json headSha,jobs` for runs `47481794669` and `47481794661` still agree on the original head `c6c8373785c99d26e72114472b9c6d4789ef7d62`. Both Python 3.15 jobs report failure. The next configured Maint 68 schedule is December 6 at 05:00 UTC. Resume verification when Maint 68 publishes a fresh #2098 head from a source that includes #5744.

### December 5 sync-core readback at 13:01 UTC

Workflows `main` points to the landed formatter fix `47a8a89659695a0281f9beca207001ec532da4ee`. Trip-planner is a configured Maint 68 canary. The post-merge Maint 68 run list was still empty, and both Python 3.15 jobs on the current #2098 head still reported failure.

Sync-core round `20261205T130039Z` still evaluated the original #2098 head. It recorded `checks_failed` and `next=repair-required-checks` from Maint 71, with `refresh_reason=None`. The target record retains `verification_pending=true`. The scheduled Maint 68 canary run is the next configured delivery opportunity. A1, A2, and A3 require the replacement head and remain open.

### December 5 sync-core readback at 13:29 UTC

Completed sync-core round `20261205T132906Z` recorded a shipment-caused Python 3.15 finding on the original head and reported a handoff to [Workflows #5714](https://github.com/stranske/Workflows/issues/5714), which is closed and names `.github/scripts/gate_summary.py` in its title. The target record still had `verification_pending=true` and Maint 71 reported `refresh_reason=None`. The PR head and both failing jobs still matched the original SHA. The first Maint 68 run after the source fix and the subsequent sync-core classification of the replacement head are still needed.

The classification receipts for that head name `scripts/check_docs_drift.py` in each of their four verdicts, beginning at 05:14:15 UTC. Each receipt links to #5714 as its handoff. The finding concerns `scripts/check_docs_drift.py`. At 14:00 UTC, sync-core round `20261205T140007Z` still reported the same handoff, `refresh_reason=None`, and zero refresh dispatches. The target still showed `verification_pending=true` on the original head. A3 requires a classification evaluated against the regenerated head.

### December 5 check of the #5714 handoff

The historical [Maint 68 source](https://github.com/stranske/Workflows/commit/95ea93dce6a27231e1e11a0f05be8822681cf8a2), landed Workflows source `47a8a89659695a0281f9beca207001ec532da4ee`, and trip-planner PR head `c6c8373785c99d26e72114472b9c6d4789ef7d62` all contain blob `a7f76eed2644a9bca577229f3394b5168ada1b1c` for `.github/scripts/gate_summary.py`. That blob includes [the #5714 fix](https://github.com/stranske/Workflows/pull/5715). Black 26.10.1 on CPython 3.15.2 left the byte-identical file unchanged with the trip-planner configuration. Neither recorded Python 3.15 job lists this file among the Black failures. The closed #5714 handoff therefore does not establish a fresh formatter defect in this file.

The December 5 13:44 UTC readback still showed zero post-fix Maint 68 runs and the original head with two failed Python 3.15 jobs. The dispatched-agent guard reserves Maint 68 for its production schedule and sync-core. The next scheduled run is December 6 at 05:00 UTC. Resume when Maint 68 publishes a corrected #2098 head and collect its matching CI job, unfiltered `make test` result from a permitted environment, and first completed sync-core classification.

### Regeneration proof for #2098

On December 5 at 14:14 UTC, GitHub still reported no Maint 68 run after #5744 landed at 12:16:26 UTC. GitHub's Contents API returned blob `b3e9ea48a502d0c39dc31a16a5952a50dd0b405b` for `scripts/check_docs_drift.py` on the original #2098 head. The pre-fix shipment has the same blob. Landed Workflows source `47a8a89659695a0281f9beca207001ec532da4ee` has corrected blob `140f30fded68f786fbac1945c78ef3e292652a02`. Sync-core round `20261205T141408Z` still evaluated the original head with `verification_pending=true` and dispatched zero refreshes.

Verify the next shipment against the source SHA recorded by its Maint 68 run. A different candidate head alone does not establish that the formatter correction shipped. At the regenerated head, compare the consumer's `scripts/check_docs_drift.py` blob with the recorded shipment source, then collect:

- The candidate SHA and its Python 3.15 checks from `gh pr view 2098 -R stranske/trip-planner --json headRefOid,statusCheckRollup`. Match the successful job to the same SHA using `gh run view <run-id> -R stranske/trip-planner --json headSha,jobs`.
- An unfiltered `make test` run in a permitted environment for A2. Check out the regenerated SHA, put the repository-selected Python 3.15 virtual environment first on `PATH`, and record `git rev-parse HEAD`, `python --version`, the test count, and the exit status. Keepalive round 11 explicitly prohibits running the full suite locally. A2 remains pending until the permitted run is recorded.
- The first completed sync-core classification for the regenerated SHA. Read the finding's file field and the matched job evidence. The historical handoff title names `.github/scripts/gate_summary.py` while the receipt's file field names `scripts/check_docs_drift.py`.

At 14:31 UTC on December 5, the Maint 68 run list still had zero entries after the source fix landed. The #2098 head and both failed Python 3.15 runs still matched `c6c8373785c99d26e72114472b9c6d4789ef7d62`. T3 and A1–A3 remain open.
