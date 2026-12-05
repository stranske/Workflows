# Issue #5752 — trip-planner maint-68 refresh verification

## Disposition

Workflows **main** at `47a8a89659695a0281f9beca207001ec532da4ee` (#5744) already contains the named-except tuple Black fixes and passes `test_black_format_matches_pre_commit_gate`.

`stranske/trip-planner` PR [#2098](https://github.com/stranske/trip-planner/pull/2098) (`sync/workflows-candidate`) still ships from **older** Workflows source `95ea93dce6a27231e1e11a0f05be8822681cf8a2` (head `c6c8373785c99d26e72114472b9c6d4789ef7d62`). CI run [47481794669](https://github.com/stranske/trip-planner/actions/runs/47481794669) reports job **Python CI / python 3.15** as **failure** on that head.

## Remaining operator action

Dispatch **Maint 68 Sync Consumer Repos** on `stranske/Workflows` for `stranske/trip-planner` with `scope_head_sha=47a8a89659695a0281f9beca207001ec532da4ee`, then re-run the issue acceptance checks on the updated sync PR head (Gate `Python CI / python 3.15`, targeted pytest, `make test` under Python 3.15.2).

Dispatched coding agents cannot start this production workflow (gh guard); sync-core or the scheduled 05:00 UTC canary must perform the refresh.

## Artifacts

- `consumer-refresh-verification.json` — structured check recorded 2026-12-05
- `trip-planner-pr-2098.json` — `gh pr view 2098` snapshot